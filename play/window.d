// SPDX-License-Identifier: GPL-2.0-or-later
//
// The picture, the keys, the mouse and the loudspeakers, through SDL.
module window;

import sdl;
import bindings: mouseButton, mouseNames;
import keys: Controls;
import pads: Pads;
import core.stdc.stdlib: calloc;
import core.time: Duration;
import std.algorithm: clamp, countUntil, max, min;
import std.exception: enforce;
import std.stdio: stderr;
import std.string: fromStringz;

private string problem(){ return SDL_GetError().fromStringz.idup; }

struct Window{
	private int width;
	private bool full, holding, writing; // whether it fills the screen, has the mouse for itself, and takes texts
	private SDL_Window* window;
	private SDL_Renderer* renderer;
	private SDL_Texture* texture;
	private Pads pads;

	/// A window for frames of this size. They fill 4 by 3 like the original's, whose
	/// pixels are higher than wide. With it come the gamepads, if they are wanted.
	this(int width,int height,bool full,bool gamepads){
		loadSDL();
		enforce(SDL_Init(SDL_INIT_VIDEO)==0,problem);
		this.width=width;
		this.full=full;
		SDL_Rect room;
		const known=SDL_GetDisplayUsableBounds(0,&room)==0;
		const scale=known?max(1,min(room.w/width,room.h*4/(3*width))):max(1,960/width);
		window=enforce(SDL_CreateWindow(
			"Doom in Silq",SDL_WINDOWPOS_CENTERED,SDL_WINDOWPOS_CENTERED,scale*width,scale*width*3/4,
			SDL_WINDOW_RESIZABLE|SDL_WINDOW_ALLOW_HIGHDPI|(full?SDL_WINDOW_FULLSCREEN_DESKTOP:0)
		),problem);
		renderer=enforce(SDL_CreateRenderer(window,-1,0),problem);
		SDL_RenderSetLogicalSize(renderer,4*width,3*width);
		texture=enforce(SDL_CreateTexture(renderer,SDL_PIXELFORMAT_RGB24,SDL_TEXTUREACCESS_STREAMING,width,height),problem);
		SDL_ShowCursor(!full);
		SDL_StopTextInput();
		if(gamepads) pads.start();
	}
	@disable this(this);
	~this(){ if(window) SDL_Quit(); }

	/// Whether it fills the screen now.
	bool fills()const{ return full; }

	void show(const ubyte[] frame){
		SDL_UpdateTexture(texture,null,frame.ptr,3*width);
		SDL_RenderClear(renderer);
		SDL_RenderCopy(renderer,texture,null,null);
		SDL_RenderPresent(renderer);
	}

	/// Whether the game needs the mouse. If so, there is no pointer, and the mouse does not
	/// stop at the edge of the screen; otherwise the pointer can leave the window, unless
	/// that is all there is. It comes back in a corner, as in Chocolate Doom.
	void hold(bool needed){
		if((needed||full)==holding) return;
		holding=!holding;
		SDL_SetRelativeMouseMode(holding);
		int width, height;
		SDL_GetWindowSize(window,&width,&height);
		if(!holding) SDL_WarpMouseInWindow(window,width-16,height-16);
		SDL_GetRelativeMouseState(null,null); // forget what that was
	}

	/// Whether the game needs a text, such as the name of a saved game. If so, what the
	/// keyboard makes of the keys counts, and one appears on the screen where there is none.
	void write(bool needed,ref Controls controls){
		if(needed==writing) return;
		writing=controls.texts=needed;
		if(needed) SDL_StartTextInput();
		else SDL_StopTextInput();
	}

	/// Tell the controls what has happened to the keys and the mouse. The result is
	/// whether the window is still open.
	bool events(ref Controls controls){
		SDL_Event event;
		while(SDL_PollEvent(&event)){
			if(event.type==SDL_QUIT) return false;
			if(event.type==SDL_MOUSEBUTTONDOWN||event.type==SDL_MOUSEBUTTONUP){
				if(event.button.button<=5) controls.put(SDL_Keysym(mouseButton+event.button.button),event.type==SDL_MOUSEBUTTONDOWN,false);
			}
			if(event.type==SDL_MOUSEWHEEL&&event.wheel.y){
				const up=(event.wheel.y>0)!=(event.wheel.direction==SDL_MOUSEWHEEL_FLIPPED);
				foreach(down;[true,false]) controls.put(SDL_Keysym(cast(int)(mouseButton+mouseNames.countUntil(up?"wheelup":"wheeldown"))),down,false);
			}
			pads.handle(event,controls);
			if(event.type==SDL_TEXTINPUT) controls.write(event.text.text.ptr.fromStringz);
			if(event.type!=SDL_KEYDOWN&&event.type!=SDL_KEYUP) continue;
			const down=event.type==SDL_KEYDOWN, again=event.key.repeat!=0, key=event.key.keysym;
			if(down&&key.scancode==SDL_SCANCODE_RETURN&&key.mod&KMOD_ALT){
				if(again) continue;
				full=!full;
				SDL_SetWindowFullscreen(window,full?SDL_WINDOW_FULLSCREEN_DESKTOP:0);
				SDL_ShowCursor(!full);
			}else controls.put(key,down,again);
		}
		// Not from the events: SDL divides those by how much larger than its picture the window is.
		int right, down;
		SDL_GetRelativeMouseState(&right,&down);
		controls.move(right,-down);
		pads.repeat(controls);
		return true;
	}
}

/// The samples that wait to be played, in a ring. SDL keeps such a queue itself for those who
/// want it, but the thread that plays from that has a stack of 64 KB only, and in the C library
/// of Ubuntu 22.04 all thread-local data of a program has to fit in there as well. One that
/// calls a function of the program has a stack of the usual size.
private struct Queue{
	private short[] ring;
	private size_t first;
	size_t length;

	/// With room for so many samples. SDL's thread is none that D knows of, so nothing here is
	/// for D's collector to look after.
	static Queue* ofSize(size_t size)nothrow @nogc{
		auto memory=calloc(1,Queue.sizeof+size*short.sizeof);
		if(!memory) return null;
		auto queue=cast(Queue*)memory;
		queue.ring=(cast(short*)(queue+1))[0..size];
		return queue;
	}

	void put(short sample)nothrow @nogc{
		if(length<ring.length) ring[(first+length++)%ring.length]=sample;
	}

	/// The next sample, or silence if there is none.
	short take()nothrow @nogc{
		if(!length) return 0;
		scope(exit){ first=(first+1)%ring.length; length--; }
		return ring[first];
	}
}

extern(C) private void fill(void* queue,ubyte* to,int size)nothrow @nogc{
	foreach(ref sample;(cast(short*)to)[0..size/short.sizeof]) sample=(cast(Queue*)queue).take();
}

/// What plays the samples. Some tics of them are waiting to be played, for when a frame
/// comes late.
struct Speaker{
	private uint device;
	private Queue* queue; // SDL's thread takes from it, but not while the device is locked
	private Duration tic;
	private int ahead=1; // how many should be waiting

	/// For so many samples a tic, for each of two sides.
	this(int samples,Duration tic){
		this.tic=tic;
		queue=enforce(Queue.ofSize(64*2*samples),"out of memory");
		SDL_AudioSpec wanted;
		wanted.freq=35*samples;
		wanted.format=AUDIO_S16SYS;
		wanted.channels=2;
		wanted.samples=512;
		wanted.callback=&fill;
		wanted.userdata=queue;
		if(SDL_Init(SDL_INIT_AUDIO)==0) device=SDL_OpenAudioDevice(null,0,&wanted,null,0);
		if(device) SDL_PauseAudioDevice(device,0);
		else stderr.writeln("There is no sound: ",problem);
	}

	bool works()const{ return device!=0; }

	/// Play the samples of a tic. The result is how much longer than a tic the next one
	/// should take: the sound card has a clock of its own, which is never quite the same.
	Duration play(const short[] sound){
		if(!device) return Duration.zero;
		SDL_LockAudioDevice(device);
		scope(exit) SDL_UnlockAudioDevice(device);
		const size=cast(long)sound.length, waiting=cast(long)queue.length;
		if(waiting>35*size) return Duration.zero; // nothing gets played, so there is nothing to keep up with
		// At the start, and when the game has been too slow for those that were waiting.
		if(!waiting){
			ahead=min(ahead+1,6);
			foreach(i;0..ahead*size) queue.put(0);
		}
		foreach(sample;sound) queue.put(sample);
		return clamp(tic*(waiting-ahead*size)/size/16,-tic/8,tic/8);
	}
}

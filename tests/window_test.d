// SPDX-License-Identifier: GPL-2.0-or-later
//
// What the program in play/ makes of the events of SDL: keys, texts, the mouse and its wheel, and
// a gamepad that is only pretended. tests/test_play.py builds this and runs it on SDL's dummy
// drivers, where there is no window to be seen.
module window_test;

import sdl, bindings, keys, window;
import core.sys.posix.dlfcn: dlopen, dlsym, RTLD_NOW;
import core.thread: msecs, Thread;
import std.format: format;
import std.stdio: writeln;

extern(C) nothrow @nogc{
	alias PushEvent=int function(SDL_Event* event);
	alias AttachVirtual=int function(int type,int axes,int buttons,int hats);
	alias Open=void* function(int device);
	alias SetButton=int function(void* joystick,int button,ubyte value);
	alias SetAxis=int function(void* joystick,int axis,short value);
	alias DetachVirtual=int function(int device);
}
void* library;
T of(T)(string name){ return cast(T)dlsym(library,(name~'\0').ptr); }

void expect(ref Controls controls,For what,const ulong[] words...){
	foreach(i,each;words){
		const got=controls.word(what);
		assert(got==each,format("word %s: %x instead of %x",i,got,each));
	}
}

void main(){
	foreach(name;["libSDL2-2.0.so.0","libSDL2.so","libSDL2-2.0.0.dylib"]) if(!library) library=dlopen((name~'\0').ptr,RTLD_NOW);
	auto window=Window(32,20,false,true);
	auto k=Controls(weapon: (next)=>next?3:2);
	auto push=of!PushEvent("SDL_PushEvent");
	void key(int place,int sym,bool down,int mod=0){
		SDL_Event event;
		event.key.type=down?SDL_KEYDOWN:SDL_KEYUP;
		event.key.keysym=SDL_Keysym(place,sym,cast(ushort)mod);
		push(&event);
	}
	void text(string written){
		SDL_Event event;
		event.type=SDL_TEXTINPUT;
		event.text.text[0..written.length]=written;
		push(&event);
	}
	void wheel(int y,uint direction=0){
		SDL_Event event;
		event.type=SDL_MOUSEWHEEL;
		event.wheel.y=y;
		event.wheel.direction=direction;
		push(&event);
	}
	assert(window.events(k));
	k.word(For.none);
	key(SDL_SCANCODE_W,'w',true);
	assert(window.events(k));
	k.expect(For.player,Bit.forward|typed('w'),Bit.forward);
	key(SDL_SCANCODE_W,'w',false);
	// With texts, what counts is what the keyboard makes of a key.
	window.write(true,k);
	key(SDL_SCANCODE_1,'1',true);
	text("!");
	key(SDL_SCANCODE_1,'1',false);
	key(SDL_SCANCODE_RETURN,13,true);
	assert(window.events(k));
	k.expect(For.typing,typed('!'),typed(Typed.enter),0);
	window.write(false,k);
	wheel(1);
	wheel(1,SDL_MOUSEWHEEL_FLIPPED);
	assert(window.events(k));
	k.expect(For.player,3*Bit.weapon,0,2*Bit.weapon,0); // they share a bit, which changes once in a word

	auto attach=of!AttachVirtual("SDL_JoystickAttachVirtual");
	if(!attach){ writeln("this SDL has no pretended gamepads"); return; }
	enum controller=1; // SDL_JOYSTICK_TYPE_GAMECONTROLLER
	const device=attach(controller,6,15,0);
	assert(device>=0);
	assert(window.events(k));
	auto pad=of!Open("SDL_JoystickOpen")(device);
	assert(pad);
	auto button=of!SetButton("SDL_JoystickSetVirtualButton");
	auto axis=of!SetAxis("SDL_JoystickSetVirtualAxis");
	void set(int number,bool down){ button(pad,number,down); assert(window.events(k)); }
	void move(int number,short value){ axis(pad,number,value); assert(window.events(k)); }
	foreach(trigger;[4,5]) move(trigger,short.min);
	k.expect(For.player,0);
	set(0,true);
	k.expect(For.player,Bit.use);
	set(0,false);
	move(1,-20_000);
	move(5,short.max);
	k.expect(For.player,Bit.forward|Bit.fire);
	move(1,-10_000); // a little back counts as before
	move(5,short.min);
	k.expect(For.player,Bit.forward);
	move(1,0);
	k.expect(For.player,0);
	move(2,short.max);
	k.expect(For.player,moved(160,0));
	move(2,-19_400);
	k.expect(For.player,moved(-40,0));
	move(2,900);
	k.expect(For.player,0);
	// In a menu, what is held repeats after a while.
	set(12,true);
	k.expect(For.menu,Bit.back,Bit.back);
	Thread.sleep(450.msecs);
	assert(window.events(k));
	k.expect(For.menu,0,Bit.back,Bit.back);
	set(12,false);
	k.expect(For.menu,0);
	// When it is gone, nothing is held any more.
	set(0,true);
	k.expect(For.player,Bit.use);
	of!DetachVirtual("SDL_JoystickDetachVirtual")(device);
	assert(window.events(k));
	k.expect(For.player,0);
	writeln("all as expected");
}

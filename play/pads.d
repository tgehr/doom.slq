// SPDX-License-Identifier: GPL-2.0-or-later
//
// Gamepads, through SDL. All that there are count as one.
module pads;

import sdl;
import bindings: pad, padButton, padNames;
import keys: Controls;
import core.time: MonoTime, msecs;
import std.math: abs;

struct Pads{
	private bool[padNames.length] down;
	private MonoTime[padNames.length] next; // when what is held repeats

	/// Look for them, now and whenever there is another one.
	void start(){ SDL_Init(SDL_INIT_GAMECONTROLLER); }

	/// Tell the controls what has happened to one of them, if that is what an event is about.
	void handle(const ref SDL_Event event,ref Controls controls){
		switch(event.type){
			case SDL_CONTROLLERDEVICEADDED: SDL_GameControllerOpen(event.device.which); break;
			case SDL_CONTROLLERDEVICEREMOVED:
				if(auto gone=SDL_GameControllerFromInstanceID(event.device.which)) SDL_GameControllerClose(gone);
				foreach(button;0..down.length) set(button,false,controls);
				controls.turn=0;
				break;
			case SDL_CONTROLLERBUTTONDOWN,SDL_CONTROLLERBUTTONUP:
				if(event.pad.button<down.length) set(event.pad.button,event.type==SDL_CONTROLLERBUTTONDOWN,controls);
				break;
			case SDL_CONTROLLERAXISMOTION: move(event.axis.axis,event.axis.value,controls); break;
			default: break;
		}
	}
	private void set(size_t button,bool now,ref Controls controls){
		if(down[button]==now) return;
		down[button]=now;
		next[button]=MonoTime.currTime+400.msecs;
		controls.put(SDL_Keysym(cast(int)(padButton+button)),now,false);
	}
	// A stick or a trigger counts as a button if it is far enough from where it rests.
	private void move(int axis,int value,ref Controls controls){
		void side(size_t button,int way){ set(button,way>(down[button]?8_000:12_000),controls); }
		const first=pad("lefttrigger")-padButton, sticks=pad("leftx-")-padButton;
		if(axis==4||axis==5) side(first+axis-4,value);
		if(axis<0||axis>3) return;
		side(sticks+2*axis,-value);
		side(sticks+2*axis+1,value);
		// The right stick turns the player, the faster the farther, unless it is for something else.
		if(axis==2&&!controls.bindings.held(SDL_Keysym(pad("rightx-")),false)&&!controls.bindings.held(SDL_Keysym(pad("rightx+")),false)){
			const far=(abs(value)-6_000)/26_767.0, turn=far>0?cast(int)(far*far*160):0;
			controls.turn=value<0?-turn:turn;
		}
	}

	/// What is held for a while repeats like a key, which moves through menus.
	void repeat(ref Controls controls){
		const now=MonoTime.currTime;
		foreach(button;0..down.length) if(down[button]&&now>=next[button]){
			next[button]=now+100.msecs;
			controls.put(SDL_Keysym(cast(int)(padButton+button)),true,true);
		}
	}
}

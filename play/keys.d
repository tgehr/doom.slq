// SPDX-License-Identifier: GPL-2.0-or-later
//
// From the keys of a keyboard to the input words of the game (src/player.slq). These
// have fewer bits than a keyboard has keys, so what a key is depends on what keys are
// for when it goes down.
module keys;

import sdl;
import std.algorithm: fold;

/// The bits of an input word.
enum Bit: ushort{
	forward=1, back=2, strafeLeft=4, strafeRight=8, turnLeft=16, turnRight=32, fire=64, use=128, run=256,
	weapon=512, menu=4096, map=8192, pause=16384, mapKeys=32768,
}
/// The bits of the weapon keys, which the keys for the automap share.
enum ushort anyWeapon=7*Bit.weapon|Bit.mapKeys;

/// What keys are for: the results of keysFor in src/doom.slq.
enum For{ player, map, menu, question, any, none }

/// What a key is in an input word, or 0. Keys that stand for a word go by the letter on
/// them, the others by their place on the keyboard.
ushort meaning(SDL_Keysym key,For what){
	const place=key.scancode;
	const digit=place>=SDL_SCANCODE_1&&place<SDL_SCANCODE_0?place-SDL_SCANCODE_1+1:0;
	if(what!=For.none&&place==SDL_SCANCODE_ESCAPE) return Bit.menu;
	final switch(what){
		case For.none: return 0;
		// Any key brings up the menu, except those that are part of a combination.
		case For.any: return place<SDL_SCANCODE_LCTRL?Bit.menu:0;
		case For.question: return key.sym=='y'?Bit.fire:key.sym=='n'||place==SDL_SCANCODE_SPACE?Bit.use:0;
		case For.menu:
			switch(place){
				case SDL_SCANCODE_UP: return Bit.forward;
				case SDL_SCANCODE_DOWN: return Bit.back;
				case SDL_SCANCODE_LEFT: return Bit.turnLeft;
				case SDL_SCANCODE_RIGHT: return Bit.turnRight;
				case SDL_SCANCODE_RETURN,SDL_SCANCODE_KP_ENTER: return Bit.fire;
				case SDL_SCANCODE_BACKSPACE: return Bit.use;
				default: return digit&&digit<=7?cast(ushort)(digit*Bit.weapon):0;
			}
		case For.map:
			int number(){
				switch(key.sym){
					case 'f': return 1; // follow the player or not
					case 'g': return 2; // grid
					case 'm': return 3; // mark a place
					case 'c': return 4; // clear the marks
					case '+','=': return 5; // closer
					case '-': return 6; // farther
					default: break;
				}
				switch(place){
					case SDL_SCANCODE_EQUALS,SDL_SCANCODE_KP_PLUS: return 5;
					case SDL_SCANCODE_MINUS,SDL_SCANCODE_KP_MINUS: return 6;
					case SDL_SCANCODE_0: return 7; // all of the level
					default: return 0;
				}
			}
			if(auto n=number()) return cast(ushort)(Bit.mapKeys|n*Bit.weapon);
			goto case;
		case For.player:
			switch(place){
				case SDL_SCANCODE_UP,SDL_SCANCODE_W: return Bit.forward;
				case SDL_SCANCODE_DOWN,SDL_SCANCODE_S: return Bit.back;
				case SDL_SCANCODE_LEFT: return Bit.turnLeft;
				case SDL_SCANCODE_RIGHT: return Bit.turnRight;
				case SDL_SCANCODE_A,SDL_SCANCODE_COMMA: return Bit.strafeLeft;
				case SDL_SCANCODE_D,SDL_SCANCODE_PERIOD: return Bit.strafeRight;
				case SDL_SCANCODE_LCTRL,SDL_SCANCODE_RCTRL: return Bit.fire;
				case SDL_SCANCODE_SPACE,SDL_SCANCODE_E: return Bit.use;
				case SDL_SCANCODE_LSHIFT,SDL_SCANCODE_RSHIFT: return Bit.run;
				case SDL_SCANCODE_TAB: return Bit.map;
				case SDL_SCANCODE_PAUSE: return Bit.pause;
				default: break;
			}
			if(key.sym=='p') return Bit.pause;
			return digit&&digit<=7?cast(ushort)(digit*Bit.weapon):0;
	}
}

/// The keys that are down, and what has happened to them that no input word shows yet.
struct Keyboard{
	private struct Event{ SDL_Keysym key; bool down, again; }
	private Event[] events;
	private ushort[SDL_NUM_SCANCODES] held; // what each key is in an input word

	/// A key goes down or up. The keyboard repeats one that is down; that is dropped if
	/// there is something else to do.
	void put(SDL_Keysym key,bool down,bool again){
		if(key.scancode<0||key.scancode>=SDL_NUM_SCANCODES||again&&events.length) return;
		events~=Event(key,down,again);
	}

	/// The input word for the next step. For the game, keys are the bits that change from
	/// one word to the next, so a bit changes only once in a word, and what else has
	/// happened to it waits: no key gets lost because it was too quick.
	ushort word(For what){
		static ushort all(ref const ushort[SDL_NUM_SCANCODES] held){ return held[].fold!((a,b)=>cast(ushort)(a|b))(ushort(0)); }
		const before=all(held);
		if(what==For.none) return before;
		while(events.length){
			const event=events[0];
			const bits=event.down?meaning(event.key,what):ushort(0), now=all(held);
			if(event.again&&what!=For.menu){ events=events[1..$]; continue; }
			auto next=held;
			if(bits&anyWeapon) foreach(ref each;next) each&=~anyWeapon;
			if(what>=For.menu&&bits&now){
				// Another key has been the same, or this one repeats: that goes up first.
				if(bits&(before^now)) break;
				foreach(ref each;held) each&=~bits;
				break;
			}
			next[event.key.scancode]=bits;
			if((all(next)^now)&(before^now)) break;
			held=next;
			events=events[1..$];
			// After one of these, keys may be for something else.
			if(bits&&(what>=For.menu||bits&(Bit.menu|Bit.map))) break;
		}
		return all(held);
	}
}

version(unittest) private{
	SDL_Keysym key(int scancode,int sym=0){ return SDL_Keysym(scancode,sym); }
	void tap(ref Keyboard keyboard,SDL_Keysym key){ keyboard.put(key,true,false); keyboard.put(key,false,false); }
	void expect(ref Keyboard keyboard,For what,const ushort[] words...){ foreach(each;words) assert(keyboard.word(what)==each); }
}
unittest{ // A key that goes down and up between two steps is down in one of them.
	Keyboard k;
	k.tap(key(SDL_SCANCODE_LCTRL));
	k.tap(key(SDL_SCANCODE_LCTRL));
	k.expect(For.player,Bit.fire,0,Bit.fire,0,0);
	// Different ones do not wait for each other.
	k.put(key(SDL_SCANCODE_W),true,false);
	k.put(key(SDL_SCANCODE_LSHIFT),true,false);
	k.put(key(SDL_SCANCODE_LEFT),true,false);
	k.expect(For.player,Bit.forward|Bit.run|Bit.turnLeft);
	// Two keys can be the same; the second one to go up counts.
	k.put(key(SDL_SCANCODE_UP),true,false);
	k.put(key(SDL_SCANCODE_W),false,false);
	k.put(key(SDL_SCANCODE_LSHIFT),false,false);
	k.put(key(SDL_SCANCODE_LEFT),false,false);
	k.expect(For.player,Bit.forward,Bit.forward);
	k.put(key(SDL_SCANCODE_UP),false,false);
	k.expect(For.player,0);
}
unittest{ // What a key is stays the same until it goes up.
	Keyboard k;
	k.put(key(SDL_SCANCODE_RETURN),true,false);
	k.expect(For.any,Bit.menu);
	k.expect(For.menu,Bit.menu,Bit.menu);
	k.put(key(SDL_SCANCODE_RETURN),false,false);
	k.tap(key(SDL_SCANCODE_RETURN));
	k.expect(For.menu,Bit.fire,0);
	// Enter is nothing for the player, nor are letters that answer a question.
	foreach(each;[key(SDL_SCANCODE_RETURN),key(SDL_SCANCODE_BACKSPACE),key(28,'y'),key(17,'n'),key(9,'f')]) k.tap(each);
	k.expect(For.player,0,0);
	k.tap(key(29,'y')); // on a keyboard where Y is in the place of Z
	k.expect(For.question,Bit.fire,0);
}
unittest{ // In a menu, a key that is held for the player is pressed anew.
	Keyboard k;
	k.put(key(SDL_SCANCODE_W),true,false);
	k.tap(key(SDL_SCANCODE_ESCAPE));
	k.tap(key(SDL_SCANCODE_UP));
	k.expect(For.player,Bit.forward|Bit.menu);
	k.expect(For.menu,0,Bit.forward,0,0);
	// One that repeats, too, but not faster than the game takes it.
	k.put(key(SDL_SCANCODE_DOWN),true,false);
	k.expect(For.menu,Bit.back,Bit.back);
	foreach(i;0..3) k.put(key(SDL_SCANCODE_DOWN),true,true);
	k.expect(For.menu,0,Bit.back,Bit.back,Bit.back);
	// In a level it goes on being held.
	k.put(key(SDL_SCANCODE_DOWN),true,true);
	k.expect(For.player,Bit.back,Bit.back);
}
unittest{ // There is one weapon key at a time.
	Keyboard k;
	k.put(key(SDL_SCANCODE_1),true,false);
	k.expect(For.player,Bit.weapon);
	k.put(key(SDL_SCANCODE_1+2),true,false);
	k.expect(For.player,3*Bit.weapon);
	k.put(key(SDL_SCANCODE_1),false,false);
	k.expect(For.map,3*Bit.weapon);
	k.put(key(9,'f'),true,false);
	k.expect(For.map,Bit.weapon|Bit.mapKeys);
	k.put(key(9,'f'),false,false);
	k.put(key(SDL_SCANCODE_1+2),false,false);
	k.expect(For.map,0);
}
unittest{ // Keys wait while the screen melts.
	Keyboard k;
	k.put(key(SDL_SCANCODE_W),true,false);
	k.expect(For.player,Bit.forward);
	k.tap(key(SDL_SCANCODE_LCTRL));
	k.put(key(SDL_SCANCODE_W),false,false);
	k.expect(For.none,Bit.forward,Bit.forward,Bit.forward);
	k.expect(For.player,Bit.forward|Bit.fire,0);
}

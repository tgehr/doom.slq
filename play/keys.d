// SPDX-License-Identifier: GPL-2.0-or-later
//
// From the keys of a keyboard and a mouse to the input words of the game
// (src/player.slq). These have fewer bits than a keyboard has keys, so what a key is
// depends on what keys are for when it goes down.
module keys;

import sdl;
import std.algorithm: clamp, fold;
import std.math: abs;

/// The bits of an input word. Between them, from bit 16 on, there are 16 for how far the
/// mouse has moved to the right, and 16 for how far ahead.
enum Bit: ulong{
	forward=1, back=2, strafeLeft=4, strafeRight=8, turnLeft=16, turnRight=32, fire=64, use=128, run=256,
	weapon=512, menu=4096, map=8192, pause=16384, mapKeys=32768, strafe=1UL<<48,
	mouseLeft=1UL<<49, mouseRight=1UL<<50, mouseMiddle=1UL<<51, spy=1UL<<52,
}
/// The bits of the weapon keys, which the keys for the automap share.
enum ulong anyWeapon=7*Bit.weapon|Bit.mapKeys;
/// How far the mouse has moved, in an input word.
ulong moved(int right,int ahead){ return cast(ulong)cast(ushort)right<<16|cast(ulong)cast(ushort)ahead<<32; }

/// The buttons of the mouse count as keys that come after those of the keyboard.
enum mouseButton=SDL_NUM_SCANCODES, places=SDL_NUM_SCANCODES+8;

/// What keys are for: the results of keysFor in src/doom.slq.
enum For{ player, map, menu, question, any, none }

/// What a key is in an input word, or 0. Keys that stand for a word go by the letter on
/// them, the others by their place on the keyboard.
ulong meaning(SDL_Keysym key,For what){
	const place=key.scancode;
	// The game knows itself what the buttons of the mouse are for.
	if(place>=mouseButton) switch(place-mouseButton){
		case SDL_BUTTON_LEFT: return Bit.mouseLeft;
		case SDL_BUTTON_RIGHT: return Bit.mouseRight;
		case SDL_BUTTON_MIDDLE: return Bit.mouseMiddle;
		default: return 0;
	}
	const digit=place>=SDL_SCANCODE_1&&place<SDL_SCANCODE_0?place-SDL_SCANCODE_1+1:0;
	if(what!=For.none&&place==SDL_SCANCODE_ESCAPE) return Bit.menu;
	if(what!=For.none&&what!=For.question&&place==SDL_SCANCODE_F12) return Bit.spy;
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
				default: return digit&&digit<=7?digit*Bit.weapon:0;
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
			if(auto n=number()) return Bit.mapKeys|n*Bit.weapon;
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
				case SDL_SCANCODE_LALT,SDL_SCANCODE_RALT: return Bit.strafe;
				case SDL_SCANCODE_TAB: return Bit.map;
				case SDL_SCANCODE_PAUSE: return Bit.pause;
				default: break;
			}
			if(key.sym=='p') return Bit.pause;
			return digit&&digit<=7?digit*Bit.weapon:0;
	}
}

/// The keys and buttons that are down, and what has happened to them and to the mouse
/// that no input word shows yet.
struct Controls{
	private struct Event{ SDL_Keysym key; bool down, again; }
	private Event[] events;
	private ulong[places] held; // what each key is in an input word
	private int right, ahead; // how far the mouse has moved
	bool noMouse; /// Whether what the mouse does means nothing.
	bool noVert; /// Whether the mouse only turns, instead of walking forward and back, too.
	/// What goes beyond the threshold in a step counts so many times, as with the drivers for DOS
	/// (AccelerateMouse of Chocolate Doom, which has the same numbers).
	double acceleration=2;
	int threshold=10; /// ditto
	int delay; /// For how many steps after the next one a word waits, in a network game.
	private int waiting; // for so many words, nobody knows yet what keys are for

	/// A key goes down or up. The keyboard repeats one that is down; that is dropped if
	/// there is something else to do.
	void put(SDL_Keysym key,bool down,bool again){
		if(key.scancode<0||key.scancode>=(noMouse?mouseButton:places)||again&&events.length) return;
		events~=Event(key,down,again);
	}
	/// The mouse has moved.
	void move(int right,int ahead){
		if(noMouse) return;
		this.right+=right;
		this.ahead+=ahead;
	}

	/// The input word for the next step. For the game, keys are the bits that change from
	/// one word to the next, so a bit changes only once in a word, and what else has
	/// happened to it waits: no key gets lost because it was too quick.
	ulong word(For what){
		const keys=keyWord(what), mouse=moved(accelerated(right),what==For.menu||!noVert?accelerated(ahead):0);
		right=ahead=0;
		return what<=For.menu?keys|mouse:keys;
	}
	private int accelerated(int way){
		const far=abs(way), more=far>threshold?(far-threshold)*acceleration+threshold:far;
		return clamp(cast(int)(way<0?-more:more),short.min,short.max);
	}
	private ulong keyWord(For what){
		static ulong all(ref const ulong[places] held){ return held[].fold!((a,b)=>a|b)(0UL); }
		const before=all(held);
		if(waiting){ waiting--; return before; }
		if(what==For.none) return before;
		while(events.length){
			const event=events[0];
			const bits=event.down?meaning(event.key,what):0UL, now=all(held);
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
			if(bits&&(what>=For.menu||bits&(Bit.menu|Bit.map))){ waiting=delay; break; }
		}
		return all(held);
	}
}

version(unittest) private{
	SDL_Keysym key(int scancode,int sym=0){ return SDL_Keysym(scancode,sym); }
	void tap(ref Controls controls,SDL_Keysym key){ controls.put(key,true,false); controls.put(key,false,false); }
	void expect(ref Controls controls,For what,const ulong[] words...){ foreach(each;words) assert(controls.word(what)==each); }
}
unittest{ // A key that goes down and up between two steps is down in one of them.
	Controls k;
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
	Controls k;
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
	Controls k;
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
	Controls k;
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
	Controls k;
	k.put(key(SDL_SCANCODE_W),true,false);
	k.expect(For.player,Bit.forward);
	k.tap(key(SDL_SCANCODE_LCTRL));
	k.put(key(SDL_SCANCODE_W),false,false);
	k.expect(For.none,Bit.forward,Bit.forward,Bit.forward);
	k.expect(For.player,Bit.forward|Bit.fire,0);
}
unittest{ // What a key has done to the menu shows later in a network game, and other keys wait for it.
	auto k=Controls(delay: 2);
	k.put(key(SDL_SCANCODE_W),true,false);
	k.tap(key(SDL_SCANCODE_ESCAPE));
	k.tap(key(SDL_SCANCODE_DOWN));
	k.tap(key(SDL_SCANCODE_RETURN));
	k.expect(For.player,Bit.forward|Bit.menu,Bit.forward|Bit.menu,Bit.forward|Bit.menu);
	k.expect(For.menu,Bit.forward|Bit.back,Bit.forward|Bit.back,Bit.forward|Bit.back,Bit.forward|Bit.fire);
	k.expect(For.none,Bit.forward|Bit.fire,Bit.forward|Bit.fire,Bit.forward|Bit.fire);
	k.expect(For.player,Bit.forward,Bit.forward);
}
unittest{ // Other eyes.
	Controls k;
	foreach(what;[For.player,For.map,For.any]){
		k.tap(key(SDL_SCANCODE_F12));
		k.expect(what,Bit.spy,0);
	}
	k.tap(key(SDL_SCANCODE_F12));
	k.expect(For.question,0,0);
}
unittest{ // The mouse moves, and what goes beyond 10 in a step counts twice.
	Controls k;
	k.put(key(SDL_SCANCODE_LALT),true,false);
	k.move(5,-1);
	k.move(-7,0);
	k.expect(For.player,Bit.strafe|0xffff_fffe_0000,Bit.strafe);
	k.put(key(SDL_SCANCODE_LALT),false,false);
	foreach(way;[[10,10,-10],[11,12,-12],[-12,-14,14],[60,110,-110],[20_000,short.max,short.min],[-1_000_000,short.min,short.max]]){
		k.move(way[0],-way[0]);
		k.expect(For.map,moved(way[1],way[2]),0);
	}
	k.acceleration=1.5;
	k.threshold=0;
	k.move(-3,5);
	k.expect(For.player,moved(-4,7));
	// If it only turns, it still moves through menus.
	k.noVert=true;
	k.move(-3,5);
	k.expect(For.player,moved(-4,0));
	k.move(-3,5);
	k.expect(For.menu,moved(-4,7));
	foreach(what;[For.question,For.any,For.none]){
		k.move(1,1);
		k.expect(what,0);
	}
}
unittest{ // Its buttons are always the same, but wait like keys.
	Controls k;
	const left=key(mouseButton+SDL_BUTTON_LEFT), right=key(mouseButton+SDL_BUTTON_RIGHT), middle=key(mouseButton+SDL_BUTTON_MIDDLE);
	foreach(what;[For.player,For.map,For.menu,For.question,For.any]){
		k.tap(right);
		k.tap(right);
		k.expect(what,Bit.mouseRight,0,Bit.mouseRight,0);
	}
	k.put(middle,true,false);
	k.put(left,true,false);
	k.expect(For.none,0);
	k.expect(For.player,Bit.mouseMiddle|Bit.mouseLeft);
	k.put(left,false,false);
	k.expect(For.player,Bit.mouseMiddle);
	k.tap(key(mouseButton+4));
	k.expect(For.player,Bit.mouseMiddle);
}
unittest{ // No mouse.
	auto k=Controls(noMouse: true);
	k.put(key(mouseButton+SDL_BUTTON_LEFT),true,false);
	k.move(3,4);
	k.expect(For.player,0);
	k.expect(For.any,0);
}

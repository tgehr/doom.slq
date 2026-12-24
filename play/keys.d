// SPDX-License-Identifier: GPL-2.0-or-later
//
// From the keys of a keyboard and a mouse to the input words of the game
// (src/player.slq). These have fewer bits than a keyboard has keys, so what a key is
// depends on what keys are for when it goes down.
module keys;

import sdl;
import std.algorithm: canFind, clamp, fold;
import std.math: abs;

/// The bits of an input word. Between them, from bit 16 on, there are 16 for how far the
/// mouse has moved to the right, and 16 for how far ahead.
enum Bit: ulong{
	forward=1, back=2, strafeLeft=4, strafeRight=8, turnLeft=16, turnRight=32, fire=64, use=128, run=256,
	weapon=512, menu=4096, map=8192, pause=16384, mapKeys=32768, strafe=1UL<<48,
	mouseLeft=1UL<<49, mouseRight=1UL<<50, mouseMiddle=1UL<<51, spy=1UL<<52,
}
/// A key that is typed: there can be one in an input word, by its number in doomkeys.h, which
/// is that of the character on it if there is one.
enum Typed{ enter=13, backspace=127, other=128, f1=187, f11=215 }
ulong typed(int number){ return cast(ulong)number<<54; } /// ditto
/// The bits of the weapon keys, which the keys for the automap share.
enum ulong anyWeapon=7*Bit.weapon|Bit.mapKeys;
/// How far the mouse has moved, in an input word.
ulong moved(int right,int ahead){ return cast(ulong)cast(ushort)right<<16|cast(ulong)cast(ushort)ahead<<32; }

/// The buttons of the mouse count as keys that come after those of the keyboard.
enum mouseButton=SDL_NUM_SCANCODES, places=SDL_NUM_SCANCODES+8;

/// What keys are for: the results of keysFor in src/doom.slq.
enum For{ player, map, menu, question, any, none, typing }

/// Something that has happened to a key, with the character that it has typed, if any. Its place on the
/// keyboard is negative if there is only a character.
struct Event{ SDL_Keysym key; bool down, again; int character; private bool counted; }

/// What a key is in an input word: bits for as long as it is held, and a number for one
/// word, as above, or 0. Keys that stand for a word go by the letter on them, the others by
/// their place on the keyboard.
struct Meaning{ ulong bits; int number; }
Meaning meaning(const Event event,For what){ /// ditto
	const key=event.key, place=key.scancode;
	// The game knows itself what the buttons of the mouse are for.
	if(place>=mouseButton) switch(place-mouseButton){
		case SDL_BUTTON_LEFT: return Meaning(Bit.mouseLeft);
		case SDL_BUTTON_RIGHT: return Meaning(Bit.mouseRight);
		case SDL_BUTTON_MIDDLE: return Meaning(Bit.mouseMiddle);
		default: return Meaning();
	}
	if(what!=For.none&&place==SDL_SCANCODE_ESCAPE) return Meaning(Bit.menu);
	if(what!=For.none&&what!=For.question&&place==SDL_SCANCODE_F12) return Meaning(Bit.spy);
	const number=typedBy(event);
	final switch(what){
		case For.none: return Meaning();
		// Any key brings up the menu, except those that are part of a combination.
		case For.any: return Meaning(0,number?number:place<SDL_SCANCODE_LCTRL?Typed.other:0);
		case For.question: return Meaning(0,number);
		case For.menu:
			switch(place){
				case SDL_SCANCODE_UP: return Meaning(Bit.forward);
				case SDL_SCANCODE_DOWN: return Meaning(Bit.back);
				case SDL_SCANCODE_LEFT: return Meaning(Bit.turnLeft);
				case SDL_SCANCODE_RIGHT: return Meaning(Bit.turnRight);
				default: return Meaning(0,number);
			}
		case For.typing:
			// With Alt, the digits from 0 to 9 are texts of their own for the other players, by the numbers from 1 to 10.
			if(key.mod&KMOD_LALT&&place>=SDL_SCANCODE_1&&place<=SDL_SCANCODE_0) return Meaning(0,(place-SDL_SCANCODE_1+1)%10+1);
			// What writes something does nothing else.
			const writes=number||key.sym>=' '&&key.sym<Typed.backspace;
			return Meaning(writes?0:held(key,For.player),number);
		// Plus and equals are the same key.
		case For.map,For.player: return Meaning(held(key,what),number=='+'?'=':number);
	}
}
/// The number of a key that is typed, or 0.
private int typedBy(const Event event){
	const place=event.key.scancode;
	if(place>=SDL_SCANCODE_F1&&place<=SDL_SCANCODE_F10) return Typed.f1+place-SDL_SCANCODE_F1;
	switch(place){
		case SDL_SCANCODE_F11: return Typed.f11;
		case SDL_SCANCODE_RETURN,SDL_SCANCODE_KP_ENTER: return Typed.enter;
		case SDL_SCANCODE_BACKSPACE: return Typed.backspace;
		case SDL_SCANCODE_KP_PLUS: return '+';
		case SDL_SCANCODE_KP_MINUS: return '-';
		default: return event.character;
	}
}
/// What a key is for the player, and perhaps for the automap, for as long as it is held.
private ulong held(const SDL_Keysym key,For what){
	const place=key.scancode, digit=place>=SDL_SCANCODE_1&&place<SDL_SCANCODE_0?place-SDL_SCANCODE_1+1:0;
	final switch(what){
		case For.menu,For.question,For.any,For.none,For.typing: assert(0);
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
			return digit&&digit<=7?digit*Bit.weapon:0;
	}
}

/// The keys and buttons that are down, and what has happened to them and to the mouse
/// that no input word shows yet.
struct Controls{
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
	bool texts; /// Whether what is typed comes as text, and not only as keys.
	bool chats; /// Whether the player can write to others, which some letters begin.
	private int waiting; // for so many words, nobody knows yet what keys are for

	/// A key goes down or up. The keyboard repeats one that is down; that is dropped if
	/// there is something else to do.
	void put(SDL_Keysym key,bool down,bool again){
		if(key.scancode<0||key.scancode>=(noMouse?mouseButton:places)||again&&events.length) return;
		events~=Event(key,down,again,!texts&&key.scancode<mouseButton&&key.sym>=' '&&key.sym<Typed.backspace?key.sym:0);
	}
	/// The last key has written something.
	void write(const(char)[] text){
		foreach(char each;text) if(each>=' '&&each<Typed.backspace){
			if(events.length&&events[$-1].down&&events[$-1].key.sym>=' '&&!events[$-1].character) events[$-1].character=each;
			else events~=Event(SDL_Keysym(-1),true,false,each);
		}
	}
	/// The mouse has moved.
	void move(int right,int ahead){
		if(noMouse) return;
		this.right+=right;
		this.ahead+=ahead;
	}

	/// The input word for the next step. For the game, keys are the bits that change from
	/// one word to the next, so a bit changes only once in a word, and what else has
	/// happened to it waits, like all but the first key that is typed: no key gets lost
	/// because it was too quick.
	ulong word(For what){
		const keys=keyWord(what), mouse=moved(accelerated(right),what==For.menu||!noVert?accelerated(ahead):0);
		right=ahead=0;
		return what<=For.menu||what==For.typing?keys|mouse:keys;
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
		const presses=what==For.menu||what==For.question||what==For.any; // nothing is held there
		int number; // of the key that is typed in this word
		while(events.length){
			const event=events[0], now=all(held);
			const mean=event.down?meaning(event,what):Meaning();
			const bits=event.counted?0:mean.bits;
			// What the menu, or whatever else knows them by their numbers, may use up.
			const special=mean.number&&(what>=For.menu||mean.number==Typed.enter||mean.number>=Typed.f1||what==For.player&&(mean.number=='-'||mean.number=='=')
				||chats&&"tgibr".canFind(cast(char)mean.number));
			if(event.again&&what!=For.menu&&what!=For.typing&&!(what==For.player&&(mean.number=='-'||mean.number=='='))){ events=events[1..$]; continue; }
			// With one of those, no other key goes down.
			if(special&&(number||now&~before)) break;
			auto next=held;
			if(bits&anyWeapon) foreach(ref each;next) each&=~anyWeapon;
			if(presses&&bits&now){
				// Another key has been the same, or this one repeats: that goes up first.
				if(bits&(before^now)) break;
				foreach(ref each;held) each&=~bits;
				break;
			}
			if(!event.counted&&event.key.scancode>=0) next[event.key.scancode]=bits;
			if((all(next)^now)&(before^now)) break;
			held=next;
			if(mean.number&&number){ events[0].counted=true; break; } // only what it types waits
			if(mean.number) number=mean.number;
			events=events[1..$];
			// After one of these, keys may be for something else.
			if(special||bits&&(presses||bits&(Bit.menu|Bit.map))){
				if(what!=For.typing||bits||number==Typed.enter) waiting=delay;
				break;
			}
		}
		return all(held)|typed(number);
	}
}

version(unittest) private{
	SDL_Keysym key(int scancode,int sym=0){ return SDL_Keysym(scancode,sym); }
	void tap(ref Controls controls,SDL_Keysym key){ controls.put(key,true,false); controls.put(key,false,false); }
	void type(ref Controls controls,string text){ foreach(char each;text) controls.tap(key(300+each,each)); }
	void expect(ref Controls controls,For what,const ulong[] words...){
		import std.format: format;
		foreach(i,each;words){
			const got=controls.word(what);
			assert(got==each,format("word %s: %x instead of %x",i,got,each));
		}
	}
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
	k.put(key(SDL_SCANCODE_UP),true,false);
	k.expect(For.player,Bit.forward,Bit.forward);
	k.expect(For.menu,Bit.forward,Bit.forward);
	k.put(key(SDL_SCANCODE_UP),false,false);
	k.expect(For.menu,0);
	k.tap(key(SDL_SCANCODE_TAB));
	k.expect(For.menu,0,0);
	k.put(key(SDL_SCANCODE_TAB),true,false);
	k.expect(For.player,Bit.map);
	k.expect(For.map,Bit.map);
}
unittest{ // One key is typed in a word.
	Controls k;
	k.type("iddt");
	k.expect(For.player,typed('i'),typed('d'),typed('d'),typed('t'),0);
	// Those that are held do not wait for each other, but what they type does.
	k.put(key(SDL_SCANCODE_W,'w'),true,false);
	k.put(key(SDL_SCANCODE_D,'d'),true,false);
	k.put(key(SDL_SCANCODE_LSHIFT),true,false);
	k.expect(For.player,Bit.forward|Bit.strafeRight|typed('w'),Bit.forward|Bit.strafeRight|Bit.run|typed('d'),Bit.forward|Bit.strafeRight|Bit.run);
	k.put(key(SDL_SCANCODE_W,'w'),false,false);
	k.put(key(SDL_SCANCODE_D,'d'),false,false);
	k.put(key(SDL_SCANCODE_LSHIFT),false,false);
	k.expect(For.player,0);
	// What may do something for the menu or the messages comes alone, and what comes after it waits.
	k.tap(key(SDL_SCANCODE_LCTRL));
	k.tap(key(SDL_SCANCODE_F1+2));
	k.tap(key(SDL_SCANCODE_LCTRL));
	k.expect(For.player,Bit.fire,typed(Typed.f1+2),Bit.fire,0);
	foreach(each;[key(SDL_SCANCODE_RETURN),key(SDL_SCANCODE_F11),key(48,'+'),key(SDL_SCANCODE_MINUS,'-')]) k.tap(each);
	k.expect(For.player,typed(Typed.enter),typed(Typed.f11),typed('='),typed('-'),0);
	// The last ones repeat, others do not.
	k.put(key(SDL_SCANCODE_KP_MINUS),true,false);
	k.expect(For.player,typed('-'));
	k.put(key(SDL_SCANCODE_KP_MINUS),true,true);
	k.expect(For.player,typed('-'),0);
	k.put(key(SDL_SCANCODE_KP_MINUS),true,true);
	k.expect(For.map,0);
	k.put(key(SDL_SCANCODE_KP_MINUS),false,false);
	k.tap(key(SDL_SCANCODE_KP_MINUS));
	k.expect(For.map,Bit.mapKeys|6*Bit.weapon|typed('-'),0);
	k.put(key(SDL_SCANCODE_F1+4),true,false);
	k.expect(For.player,typed(Typed.f1+4));
	k.put(key(SDL_SCANCODE_F1+4),true,true);
	k.expect(For.player,0,0);
}
unittest{ // In a menu and where any key counts.
	Controls k;
	foreach(what;[For.menu,For.question,For.any]){
		k.tap(key(29,'y')); // on a keyboard where Y is in the place of Z
		k.tap(key(SDL_SCANCODE_RETURN));
		k.tap(key(SDL_SCANCODE_BACKSPACE));
		k.tap(key(SDL_SCANCODE_1,'1'));
		k.expect(what,typed('y'),typed(Typed.enter),typed(Typed.backspace),typed('1'),0);
	}
	k.tap(key(SDL_SCANCODE_LEFT));
	k.tap(key(SDL_SCANCODE_LCTRL));
	k.expect(For.any,typed(Typed.other),0);
}
unittest{ // A name is typed.
	Controls k;
	k.type("a b");
	k.tap(key(SDL_SCANCODE_W,'w'));
	k.expect(For.typing,typed('a'),typed(' '),typed('b'),typed('w'),0);
	// With texts, the characters are those that the keyboard makes; one that comes late counts, too.
	k.texts=true;
	k.put(key(SDL_SCANCODE_1,'1'),true,false);
	k.write("!");
	k.put(key(SDL_SCANCODE_1,'1'),false,false);
	k.put(key(SDL_SCANCODE_W,'w'),true,false);
	k.expect(For.typing,typed('!'),0);
	k.write("W");
	k.put(key(SDL_SCANCODE_W,'w'),false,false);
	k.write("äx");
	k.tap(key(SDL_SCANCODE_BACKSPACE));
	k.tap(key(SDL_SCANCODE_RETURN));
	k.tap(key(SDL_SCANCODE_ESCAPE));
	k.expect(For.typing,typed('W'),typed('x'),typed(Typed.backspace),typed(Typed.enter),Bit.menu,0);
	// What writes nothing is for the player.
	k.put(key(SDL_SCANCODE_LEFT),true,false);
	k.expect(For.typing,Bit.turnLeft,Bit.turnLeft);
	k.put(key(SDL_SCANCODE_LEFT),false,false);
	k.expect(For.typing,0);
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
	k.expect(For.map,Bit.weapon|Bit.mapKeys|typed('f'));
	k.put(key(9,'f'),false,false);
	k.put(key(SDL_SCANCODE_1+2),false,false);
	k.expect(For.map,0);
	// Letters do something on the automap, and are typed, too.
	k.tap(key(9,'f'));
	k.expect(For.map,Bit.weapon|Bit.mapKeys|typed('f'),0);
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
	k.expect(For.menu,Bit.forward|Bit.back,Bit.forward|Bit.back,Bit.forward|Bit.back,Bit.forward|typed(Typed.enter));
	k.expect(For.none,Bit.forward,Bit.forward,Bit.forward);
	k.expect(For.player,Bit.forward,Bit.forward);
	// The letters of a name need not, but what comes after it does.
	k.type("ab");
	k.tap(key(SDL_SCANCODE_RETURN));
	k.type("c");
	k.expect(For.typing,Bit.forward|typed('a'),Bit.forward|typed('b'),Bit.forward|typed(Typed.enter),Bit.forward,Bit.forward);
	k.expect(For.player,Bit.forward|typed('c'),Bit.forward);
}
unittest{ // Writing to others.
	auto k=Controls(delay: 1, chats: true);
	k.type("wt1");
	k.expect(For.player,typed('w'),typed('t'),0);
	auto one=key(SDL_SCANCODE_1,'1'), zero=key(SDL_SCANCODE_0,'0');
	k.expect(For.typing,typed('1'));
	one.mod=zero.mod=KMOD_LALT;
	k.tap(one);
	k.tap(zero);
	k.expect(For.typing,typed(2),typed(1),0);
	k.texts=true;
	k.put(one,true,false);
	k.write("1");
	k.expect(For.typing,typed(2),0);
	k.texts=false;
	k.type("g");
	k.expect(For.map,Bit.mapKeys|2*Bit.weapon|typed('g'));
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

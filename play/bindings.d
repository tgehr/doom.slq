// SPDX-License-Identifier: GPL-2.0-or-later
//
// What keys, the buttons of the mouse and those of a gamepad do for the player. All of them
// have names, so that a file of settings can say it.
module bindings;

import sdl;
import std.algorithm: countUntil, map;
import std.array: array;
import std.ascii: isAlpha, toLower;
import std.conv: to;

/// The bits of an input word. Between them, from bit 16 on, there are 16 for how far the
/// mouse has moved to the right, and 16 for how far ahead.
enum Bit: ulong{
	forward=1, back=2, strafeLeft=4, strafeRight=8, turnLeft=16, turnRight=32, fire=64, use=128, run=256,
	weapon=512, menu=4096, map=8192, pause=16384, mapKeys=32768, strafe=1UL<<48,
	mouseLeft=1UL<<49, mouseRight=1UL<<50, mouseMiddle=1UL<<51, spy=1UL<<52,
	// These are for the program: the number of a weapon key takes their place.
	previousWeapon=1UL<<62, nextWeapon=1UL<<63,
}

/// Whatever can go down has a place: keys that of SDL, and after them come the buttons of the
/// mouse, with the two ways in which its wheel turns, and those of a gamepad, with both of its
/// triggers and the four ways in which each of its sticks can go.
enum mouseButton=SDL_NUM_SCANCODES, padButton=mouseButton+8, places=padButton+padNames.length;
immutable mouseNames=["","left","middle","right","x1","x2","wheelup","wheeldown"]; /// ditto
immutable padNames=[ /// ditto
	"a","b","x","y","back","guide","start","leftstick","rightstick","leftshoulder","rightshoulder","dpup","dpdown","dpleft","dpright",
	"misc1","paddle1","paddle2","paddle3","paddle4","touchpad","lefttrigger","righttrigger",
	"leftx-","leftx+","lefty-","lefty+","rightx-","rightx+","righty-","righty+",
];
/// The place of a button of a gamepad.
int pad(string name){ return cast(int)(padButton+padNames.countUntil(name)); }

/// The names of keys are those that SDL has for them, which are the ones on a keyboard from the USA.
immutable string[SDL_NUM_SCANCODES] keyNames=(){
	string[SDL_NUM_SCANCODES] names;
	foreach(i;0..26) names[SDL_SCANCODE_A+i]=[cast(char)('A'+i)];
	foreach(i;0..10) names[SDL_SCANCODE_1+i]=[cast(char)('0'+(i+1)%10)];
	foreach(i;0..12) names[SDL_SCANCODE_F1+i]="F"~(i+1).to!string;
	foreach(i;0..12) names[104+i]="F"~(i+13).to!string;
	foreach(i,name;["Return","Escape","Backspace","Tab","Space","-","=","[","]","\\","#",";","'","`",",",".","/","CapsLock"]) names[SDL_SCANCODE_RETURN+i]=name;
	foreach(i,name;[
		"PrintScreen","ScrollLock","Pause","Insert","Home","PageUp","Delete","End","PageDown","Right","Left","Down","Up","Numlock",
		"Keypad /","Keypad *","Keypad -","Keypad +","Keypad Enter",
	]) names[70+i]=name;
	foreach(i;0..10) names[89+i]="Keypad "~((i+1)%10).to!string;
	names[99]="Keypad .";
	names[101]="Application";
	foreach(i,name;["Left Ctrl","Left Shift","Left Alt","Left GUI","Right Ctrl","Right Shift","Right Alt","Right GUI"]) names[SDL_SCANCODE_LCTRL+i]=name;
	return names;
}();

/// Something that a player can do, by the name that it has in the settings, which the original or
/// Chocolate Doom has given it if they have such a thing, and what does it unless the settings
/// say something else.
struct Action{ string name; ulong bits; string[] usual; }
immutable Action[] actions=[ /// ditto
	Action("key_up",Bit.forward,["Up","W"]), Action("key_down",Bit.back,["Down","S"]),
	Action("key_left",Bit.turnLeft,["Left"]), Action("key_right",Bit.turnRight,["Right"]),
	Action("key_strafeleft",Bit.strafeLeft,["A",","]), Action("key_straferight",Bit.strafeRight,["D","."]),
	Action("key_fire",Bit.fire,["Left Ctrl","Right Ctrl"]), Action("key_use",Bit.use,["Space","E"]),
	Action("key_strafe",Bit.strafe,["Left Alt","Right Alt"]), Action("key_speed",Bit.run,["Left Shift","Right Shift"]),
	Action("key_weapon1",1*Bit.weapon,["1"]), Action("key_weapon2",2*Bit.weapon,["2"]), Action("key_weapon3",3*Bit.weapon,["3"]),
	Action("key_weapon4",4*Bit.weapon,["4"]), Action("key_weapon5",5*Bit.weapon,["5"]), Action("key_weapon6",6*Bit.weapon,["6"]),
	Action("key_weapon7",7*Bit.weapon,["7"]), Action("key_prevweapon",Bit.previousWeapon), Action("key_nextweapon",Bit.nextWeapon),
	Action("key_map_toggle",Bit.map,["Tab"]), Action("key_pause",Bit.pause,["Pause"]), Action("key_spy",Bit.spy,["F12"]),
	// On the automap.
	Action("key_map_follow",Bit.mapKeys|1*Bit.weapon,["F"]), Action("key_map_grid",Bit.mapKeys|2*Bit.weapon,["G"]),
	Action("key_map_mark",Bit.mapKeys|3*Bit.weapon,["M"]), Action("key_map_clearmark",Bit.mapKeys|4*Bit.weapon,["C"]),
	Action("key_map_zoomin",Bit.mapKeys|5*Bit.weapon,["=","+","Keypad +"]), Action("key_map_zoomout",Bit.mapKeys|6*Bit.weapon,["-","Keypad -"]),
	Action("key_map_maxzoom",Bit.mapKeys|7*Bit.weapon,["0"]),
	Action("mouseb_fire",Bit.mouseLeft,["left"]), Action("mouseb_strafe",Bit.mouseRight,["right"]), Action("mouseb_forward",Bit.mouseMiddle,["middle"]),
	Action("mouseb_backward",Bit.back), Action("mouseb_use",Bit.use), Action("mouseb_speed",Bit.run), Action("mouseb_strafeleft",Bit.strafeLeft),
	Action("mouseb_straferight",Bit.strafeRight), Action("mouseb_prevweapon",Bit.previousWeapon,["wheeldown"]), Action("mouseb_nextweapon",Bit.nextWeapon,["wheelup"]),
	Action("joyb_forward",Bit.forward,["lefty-","dpup"]), Action("joyb_backward",Bit.back,["lefty+","dpdown"]),
	Action("joyb_left",Bit.turnLeft,["dpleft"]), Action("joyb_right",Bit.turnRight,["dpright"]),
	Action("joyb_strafeleft",Bit.strafeLeft,["leftx-"]), Action("joyb_straferight",Bit.strafeRight,["leftx+"]),
	Action("joyb_fire",Bit.fire,["righttrigger"]), Action("joyb_use",Bit.use,["a","rightstick"]), Action("joyb_strafe",Bit.strafe),
	Action("joyb_speed",Bit.run,["lefttrigger","x"]), Action("joyb_prevweapon",Bit.previousWeapon,["leftshoulder"]),
	Action("joyb_nextweapon",Bit.nextWeapon,["rightshoulder"]), Action("joyb_toggle_automap",Bit.map,["y"]), Action("joyb_pause",Bit.pause,["back"]),
];
private bool forMap(string action){ return action.length>8&&action[0..8]=="key_map_"&&action!="key_map_toggle"; }

/// What does each of these things now.
struct Bindings{
	/// A key counts by its place, or on the automap also by the character on it.
	private static struct Switch{ int place=-1; int letter; string name; }
	private Switch[][actions.length] switches=(){
		Switch[][actions.length] found;
		foreach(i,action;actions) found[i]=action.usual.map!(name=>named(action.name,name)).array;
		return found;
	}();

	/// Something by its name, for an action; its name is null if there is no such thing.
	private static Switch named(string action,string name){
		static long among(T)(T names,string name){ return name.length?names[].countUntil(name):-1; }
		if(action[0..5]=="mouse"){
			const at=among(mouseNames,name);
			return at<0?Switch.init:Switch(cast(int)(mouseButton+at),0,name);
		}
		if(action[0..3]=="joy"){
			const at=among(padNames,name);
			return at<0?Switch.init:Switch(cast(int)(padButton+at),0,name);
		}
		const place=cast(int)among(keyNames,name);
		if(action.forMap&&name.length==1) return Switch(name[0].isAlpha?-1:place,name[0].toLower,name);
		return place<0?Switch.init:Switch(place,0,name);
	}
	/// Let these things, and nothing else, do what the action with a name does. The result
	/// is whether there is such an action.
	bool bind(string action,const string[] names,out string[] unknown){
		const at=actions.countUntil!(each=>each.name==action);
		if(at<0) return false;
		switches[at]=null;
		foreach(name;names){
			auto found=named(action,name.idup);
			if(found.name.length) switches[at]~=found;
			else unknown~=name.idup;
		}
		return true;
	}
	/// The names of what does it.
	const(string)[] names(string action)const{ return switches[actions.countUntil!(each=>each.name==action)].map!(each=>each.name).array; }

	/// The bits for something that is down, for the player or on the automap.
	ulong held(const SDL_Keysym key,bool onMap)const{
		ulong bits(bool map){
			ulong found;
			foreach(i,action;actions) if(action.name.forMap==map) foreach(each;switches[i]){
				if(each.place>=0&&each.place==key.scancode||each.letter&&each.letter==key.sym) found|=action.bits;
			}
			return found;
		}
		const map=onMap?bits(true):0;
		return map?map:bits(false);
	}
}
unittest{
	Bindings b;
	ulong of(int place,int sym=0,bool onMap=false){ return b.held(SDL_Keysym(place,sym),onMap); }
	assert(of(SDL_SCANCODE_W,'z')==Bit.forward&&of(SDL_SCANCODE_LCTRL)==Bit.fire&&of(SDL_SCANCODE_1+2)==3*Bit.weapon);
	// Letters count by what is on them on the automap, and other keys there by their places, too.
	assert(of(SDL_SCANCODE_A,'f',true)==(Bit.mapKeys|Bit.weapon)&&of(9,'x',true)==0);
	assert(of(SDL_SCANCODE_0,'a',true)==(Bit.mapKeys|7*Bit.weapon)&&of(SDL_SCANCODE_A,'q',true)==Bit.strafeLeft);
	assert(of(mouseButton+SDL_BUTTON_LEFT)==Bit.mouseLeft&&of(pad("righttrigger"))==Bit.fire&&of(pad("lefty-"))==Bit.forward);
	string[] unknown;
	assert(b.bind("key_up",["I","Keypad 8","Nothing"],unknown)&&unknown==["Nothing"]&&b.names("key_up")==["I","Keypad 8"]);
	assert(of(SDL_SCANCODE_W)==0&&of(SDL_SCANCODE_A+8)==Bit.forward&&of(96)==Bit.forward);
	assert(b.bind("mouseb_use",["right"],unknown)&&!unknown.length&&of(mouseButton+SDL_BUTTON_RIGHT)==(Bit.use|Bit.mouseRight));
	assert(!b.bind("key_jump",["J"],unknown));
	assert(b.bind("key_down",[],unknown)&&of(SDL_SCANCODE_DOWN)==0);
	assert(Bindings.init.names("key_up")==["Up","W"]);
	// Everything that is usual has a name.
	foreach(action;actions) assert(Bindings.init.names(action.name)==action.usual,action.name);
}

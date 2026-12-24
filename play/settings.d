// SPDX-License-Identifier: GPL-2.0-or-later
//
// What stays as it is from one run of the program to the next: the options of the game, and
// what keys and buttons do. It is in a file like the default.cfg of the original, with a name
// and a value in each line. Names that the original or Chocolate Doom has mean the same here.
module settings;

import bindings;
import std.algorithm: clamp, map, startsWith;
import std.array: appender, join;
import std.conv: ConvException, to;
import std.format: format;
import std.string: lineSplitter, stripLeft;

struct Settings{
	/// The options of the game, as an input word that sets them (src/state.slq).
	ulong options;
	// Those of the program, under the names of their lines.
	@("use_mouse") bool mouse=true; /// Whether there is a mouse.
	@("novert") bool noVert; /// Whether it only turns, instead of walking forward and back, too.
	@("mouse_acceleration") double acceleration=2; /// How many times the steps of the mouse beyond a number of them in a tic count.
	@("mouse_threshold") int threshold=10; /// ditto
	@("use_joystick") bool pad=true; /// Whether there are gamepads.
	@("always_run") bool alwaysRun; /// Whether the player runs unless the key for that is held.
	@("fullscreen") bool full; /// Whether the window fills the screen.
	@("show_endoom") bool textScreen=true; /// Whether the text of the original goes to the terminal at the end.
	/// What Alt with a digit writes to the other players, or null for the usual text.
	string[10] macros;
	Bindings bindings; /// ditto

	/// Where in the word each of the options is, and how many bits it has.
	private static struct Option{ string name; int shift, bits; }
	private static immutable Option[] inWord=[
		Option("mouse_sensitivity",6,4), Option("sfx_volume",10,4), Option("music_volume",14,4), Option("show_messages",0,1),
		Option("screenblocks",2,4), Option("detaillevel",1,1), Option("usegamma",18,3),
	];
	private const(string)[] others; // lines that mean nothing here, which stay

	/// Take over what a file says. What there is no such thing as is told, and is as it was.
	void read(const(char)[] text,void delegate(string) tell){
		foreach(line;text.lineSplitter){
			const parts=words(line);
			if(parts.length&&(parts[0].startsWith("#")||!take(parts[0],parts[1..$],tell))) others~=line.idup;
		}
	}
	/// The words of a line, of which those that contain blanks are in quotation marks.
	private static string[] words(const(char)[] line){
		string[] found;
		for(line=line.stripLeft;line.length;line=line.stripLeft){
			const quoted=line[0]=='"';
			if(quoted) line=line[1..$];
			size_t end;
			while(end<line.length&&(quoted?line[end]!='"':line[end]!=' '&&line[end]!='\t')) end++;
			found~=line[0..end].idup;
			line=line[quoted&&end<line.length?end+1:end..$];
		}
		return found;
	}
	private bool take(string name,const string[] values,void delegate(string) tell){
		string[] unknown;
		if(bindings.bind(name,values.length==1&&!values[0].length?null:values,unknown)){
			foreach(each;unknown) tell(format("%s: there is no %s",name,each));
			return true;
		}
		const value=values.length?values[0]:"";
		try{
			foreach(option;inWord) if(option.name==name){
				const most=(1<<option.bits)-1;
				options=options&~(cast(ulong)most<<option.shift)|cast(ulong)clamp(value.to!int,0,most)<<option.shift;
				return true;
			}
			static foreach(field;__traits(allMembers,Settings)) static if(is(typeof(__traits(getAttributes,mixin(field))[0])==string)){
				if(name==__traits(getAttributes,mixin(field))[0]){
					static if(is(typeof(mixin(field))==bool)) mixin(field)=value.to!int!=0;
					else{
						const number=value.to!(typeof(mixin(field)));
						if(number>=0) mixin(field)=number; // also not if it is none
						else tell(format("%s cannot be %s",name,value));
					}
					return true;
				}
			}
		}catch(ConvException){
			tell(format("%s cannot be %s",name,value.length?value:"nothing"));
			return true;
		}
		if(name.length==10&&name.startsWith("chatmacro")&&name[9]>='0'&&name[9]<='9'){
			macros[name[9]-'0']=value;
			return true;
		}
		return false;
	}

	/// All of it as such a file.
	string toString()const{
		auto text=appender!string;
		void line(T)(string name,T value){ text~=format("%-25s %s\n",name,value); }
		foreach(option;inWord) line(option.name,options>>option.shift&(1<<option.bits)-1);
		static foreach(field;__traits(allMembers,Settings)) static if(is(typeof(__traits(getAttributes,mixin(field))[0])==string)){
			static if(is(typeof(mixin(field))==const bool)) line(__traits(getAttributes,mixin(field))[0],mixin(field)?1:0);
			else line(__traits(getAttributes,mixin(field))[0],mixin(field));
		}
		foreach(i,each;macros) if(each!is null) line(format("chatmacro%s",i),'"'~each~'"');
		foreach(action;actions){
			const names=bindings.names(action.name);
			line(action.name,names.length?names.map!(name=>'"'~name~'"').join(" "):`""`);
		}
		foreach(each;others) text~=each~"\n";
		return text[];
	}
}
unittest{
	string[] told;
	auto s=Settings(1UL<<62|10<<2|5<<6|8<<10|8<<14|1);
	const usual=s.toString;
	s.read(usual,(text){ told~=text; });
	assert(s.toString==usual&&!told.length);
	s.read("# mine\n\nscreenblocks 7\nusegamma\t\t 2\nsfx_volume 99\nnovert 1\nmouse_acceleration 1.5\nchatmacro3 \"Over  here!\"\n"
		~"key_up \"I\" \"Left Ctrl\"\nkey_use \"\"\nsnd_channels 3\n",(text){ told~=text; });
	assert(!told.length);
	assert(s.options==(1UL<<62|7<<2|5<<6|15<<10|8<<14|1|2<<18));
	assert(s.noVert&&s.acceleration==1.5&&s.macros[3]=="Over  here!"&&s.macros[4]is null);
	assert(s.bindings.names("key_up")==["I","Left Ctrl"]&&!s.bindings.names("key_use").length);
	// Another reader gets the same, with the lines that it does not know, too.
	auto t=Settings(1UL<<62);
	t.read(s.toString,(text){ told~=text; });
	assert(t.toString==s.toString&&!told.length);
	assert(t.toString.lineSplitter.map!stripLeft.canFind("snd_channels 3")&&t.toString.startsWith("mouse_sensitivity         5\n"));
	// What makes no sense changes nothing.
	t.read("mouse_threshold many\nmouse_threshold -3\nkey_fire \"Fire\" \"F\"\nusegamma\n",(text){ told~=text; });
	assert(told==["mouse_threshold cannot be many","mouse_threshold cannot be -3","key_fire: there is no Fire","usegamma cannot be nothing"]);
	assert(t.threshold==10&&t.bindings.names("key_fire")==["F"]);
}
version(unittest) import std.algorithm: canFind;

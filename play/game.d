// SPDX-License-Identifier: GPL-2.0-or-later
//
// The game for the rest of the program: the functions of src/play.slq as slq2d has
// compiled them. Only this file knows what that looks like: an integer is a long, an
// array a long[], and a tuple a struct with the fields f0, f1 and so on, also one of a few
// equal things.
module game;

import slqmain;
import keys: For;
import std.array: array, join;
import std.algorithm: any, map;
import std.conv: to;
import std.exception: enforce;
import std.format: format;
import std.range: iota;
import std.traits: Parameters;
version(Circuit) import steps: Steps;

/// Everything that the game goes on from. It is a value: nothing changes one that is kept.
alias State=typeof(slq_playStart());

private alias Step=typeof(slq_playStep(Parameters!slq_playStep.init));

/// What a step can ask for (src/menu.slq); SAVE and LOAD are followed by one for each slot.
enum Request{ nothing=0, quit=1, save=16, load=32 }
enum slotCount=6;

struct Game{
	int width, height, samples; // the size of a frame, and samples for each side and step
	int seats; /// How many can play together.
	int seat; /// The number of the one who plays here, from 0 on.
	State state;
	private typeof(slq_playMusic()) music;
	private typeof(slq_playScreens()) screens; // what shows where a level has a hole
	private State before; // the last step has begun with these
	private typeof(slq_playMusic()) heard; // ditto
	private typeof(slq_playScreens()) seen; // ditto
	private Parameters!slq_playStep[3] given; // ditto
	const(ubyte)[] frame; // three bytes for each pixel, row by row
	short[] sound; // left and right by turns
	version(Circuit) Steps circuit; /// What runs the steps instead of the function, if it is there.

	static Game start(){
		auto size=slq_playSize();
		return Game(size.f0.to!int,size.f1.to!int,size.f2.to!int,slq_playSeats().to!int,0,slq_playStart(),slq_playMusic(),slq_playScreens());
	}
	/// A network game instead: a map, a skill level from 1 to 5, how many play, and as rules the
	/// kind of deathmatch or 0, options, and the minutes after which a level of one ends, or 0.
	void together(int map,int skill,int players,const int[3] rules){
		state=slq_playNetStart(map,skill,players,rules[0],rules[1],rules[2]);
	}
	/// The text that the original ends with: characters and colours by turns, 80 in a row; null if there is none.
	static ubyte[] textScreen(){
		auto cells=slq_playTextScreen().map!(each=>cast(ubyte)each).array;
		return cells.any?cells:null;
	}
	/// How many play, with those who have left.
	int players(){ return slq_playPlayers(state).to!int; }
	/// The maps that there are, by the names that they have in a WAD.
	static string[] maps(){
		return iota(0,slq_playMaps().to!int).map!((map){
			auto name=slq_playMapName(map);
			return name.f0?format("E%sM%s",name.f0,name.f1):format("MAP%02d",name.f1);
		}).array;
	}
	/// One tic and one frame, with the words of all who play.
	void step(const ulong[] words...){
		const(ulong)[] padded=words~new ulong[seats-words.length];
		before=state;
		heard=music;
		seen=screens;
		given=withNumbers(given.init,padded);
		version(Circuit) if(circuit){ take(ofCircuit,before); return; }
		take(ofFunction,before);
	}
	private Step ofFunction(){ return slq_playStep(before,heard,seen,given,seat); }
	version(Circuit){
		private Step ofCircuit(){ return circuit.step!Step(before,heard,seen,given,3*((width+7)/8)*height,2*samples); }
		/// Run the last step as a circuit as well, and see whether that gives the same.
		void compare(Steps circuit){
			this.circuit=circuit;
			scope(exit) this.circuit=null;
			enforce(ofCircuit==ofFunction,"the circuit gives something else than the function");
		}
		/// Let the level be over.
		void leave(){ state=slq_playLeaving(state); }
	}
	/// The same step once more, but with the saved game that it loads.
	void stepFrom(State copy){ take(slq_playStepFrom(before,copy,heard,seen,given,seat),copy); }
	/// The saved game that the last step wants to have kept.
	State savedGame(){ return slq_playSavedGame(before,given); }
	private void take(Step next,State copy){
		// Every step has the same size, whatever happens in it, and so a tic can need more than one.
		if(slq_playUnfinished(next.f0)){
			auto played=next.f0;
			while(slq_playUnfinished(played)) played=slq_playOn(played,copy);
			next=slq_playStepAfter(before,played,heard,seen,given,seat);
		}
		state=next.f0;
		music=next.f1;
		screens=next.f2;
		// There are eight bytes in a number, and in the last one of a row some may only fill it up.
		const bytes=cast(const(ubyte)[])next.f3;
		const filled=bytes.length/height;
		frame=filled==3*width?bytes:iota(height).map!(row=>bytes[filled*row..filled*row+3*width]).join;
		sound=next.f4.map!(each=>cast(short)each).array;
	}
	int request(){ return slq_playRequest(state,seat).to!int; }
	For keysFor(){ return slq_playKeysFor(state,seat).to!int.to!For; }
	/// The keys that count for the player here, as bits of an input word.
	ulong countingKeys(){ return cast(ulong)slq_playCountingKeys(state,seat); }
	bool usesMouse(){ return slq_playUsesMouse(state,seat)!=0; }
	/// Whether something is missing in the frame, because a view has only so much room.
	bool isCut(){ return slq_playCut(state,seat)!=0; }
	/// The options of the player here, as an input word that sets them.
	ulong options(){ return cast(ulong)slq_playOptions(state,seat); }
	/// The number of the weapon key for the next weapon, or the one before.
	int weapon(bool next){ return slq_playNextWeapon(state,seat,next).to!int; }
	/// How long the name of a saved game is that is being typed, or -1.
	int nameLength(){ return slq_playNameLength(state,seat).to!int; }
	/// Go on with a network game that has been saved.
	void resume(State copy){ state=slq_playNetRestored(copy); }
	void offer(State copy,int slot){ state=slq_playOffering(state,copy,slot); }

	/// Digests of the level without the table of its players, and of the whole state as in src/replay.slq.
	uint[2] digests(){
		uint level=digest!int(null);
		foreach(i,table;state.f0.tupleof) static if(i) level=digest(numbers(table),level);
		return [level,digest(numbers(state.f1),digest(numbers(state.f0)))];
	}
	/// One of what all computers of a network game have in common.
	uint common(){ return digest(numbers(slq_playShared(state))); }
}

uint digest(T)(const T[] numbers,uint start=2166136261){
	foreach(each;numbers) start=start*257+cast(uint)each+1;
	return start;
}

/// All numbers of a value, in order. The state has none of more than 32 bits.
int[] numbers(T)(const T value){
	static if(is(T==struct)){
		int[] found;
		foreach(part;value.tupleof) found~=numbers(part);
		return found;
	}else static if(is(T:long)) return [value.to!int];
	else return value.map!(each=>each.to!int).array;
}
/// The value that has these numbers, and otherwise the shape of another one.
T withNumbers(T,N)(T shape,ref const(N)[] numbers){
	T value;
	static if(is(T==struct)) foreach(i,part;shape.tupleof) value.tupleof[i]=withNumbers(part,numbers);
	else static if(is(T:ulong)){ value=numbers[0]; numbers=numbers[1..$]; }
	else{ value=numbers[0..shape.length].to!T; numbers=numbers[shape.length..$]; }
	return value;
}

/// What went wrong, with the place in the Silq code where that is known.
string describe(Exception e){
	auto failed=cast(SlqError)e;
	return failed&&failed.rendered.length?failed.rendered:e.msg;
}

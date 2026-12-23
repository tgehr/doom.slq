// SPDX-License-Identifier: GPL-2.0-or-later
//
// The game for the rest of the program: the functions of src/play.slq as slq2d has
// compiled them. Only this file knows what that looks like: an integer is a long, an
// array a long[], and a tuple a struct with the fields f0, f1 and so on.
module game;

import slqmain;
import keys: For;
import std.array: array;
import std.algorithm: map;
import std.conv: to;

/// Everything that the game goes on from. It is a value: nothing changes one that is kept.
alias State=typeof(slq_playStart());

/// What a step can ask for (src/menu.slq); SAVE and LOAD are followed by one for each slot.
enum Request{ nothing=0, quit=1, save=16, load=32 }
enum slotCount=6;

struct Game{
	int width, height, samples; // the size of a frame, and samples for each side and step
	State state;
	private typeof(slq_playMusic()) music;
	ubyte[] frame; // three bytes for each pixel, row by row
	short[] sound; // left and right by turns

	static Game start(){
		auto size=slq_playSize();
		return Game(size.f0.to!int,size.f1.to!int,size.f2.to!int,slq_playStart(),slq_playMusic());
	}
	/// One tic and one frame.
	void step(ulong input){
		auto next=slq_playStep(state,music,input);
		state=next.f0;
		music=next.f1;
		frame=next.f2.map!(each=>cast(ubyte)each).array;
		sound=next.f3.map!(each=>cast(short)each).array;
	}
	int request(){ return slq_playRequest(state).to!int; }
	For keysFor(){ return slq_playKeysFor(state).to!int.to!For; }
	bool usesMouse(){ return slq_playUsesMouse(state)!=0; }
	void restore(State copy){ state=slq_playRestored(copy,state); }
	void offer(State copy,int slot){ state=slq_playOffering(state,copy,slot); }

	/// Digests of the level and of the whole state, as in src/replay.slq.
	uint[2] digests(){
		const level=digest(numbers(state.f0));
		return [level,digest(numbers(state.f1),level)];
	}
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
T withNumbers(T)(T shape,ref const(int)[] numbers){
	T value;
	static if(is(T==struct)) foreach(i,part;shape.tupleof) value.tupleof[i]=withNumbers(part,numbers);
	else static if(is(T:long)){ value=numbers[0]; numbers=numbers[1..$]; }
	else{ value=numbers[0..shape.length].to!T; numbers=numbers[shape.length..$]; }
	return value;
}

/// What went wrong, with the place in the Silq code where that is known.
string describe(Exception e){
	auto failed=cast(SlqError)e;
	return failed&&failed.rendered.length?failed.rendered:e.msg;
}

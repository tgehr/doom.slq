// SPDX-License-Identifier: GPL-2.0-or-later
//
// A step of the game that is run as a circuit (circuit/, and tools/circuits.py, which makes it), and not as the function of src/play.slq. The circuit
// gives back what the function is given, the state, what plays the music, what shows where a level has a hole, and the input words, and after that
// comes what the function gives.
module steps;
version(Circuit):

import circuit.interpreter: Counts, Interpreter;
import circuit.program: Program;
import circuit.qubits: clearAll, load, turn;
import std.algorithm: sum;
import std.file: exists;
import std.path: buildPath;
import std.traits: Unqual;

/// How many qubits each integer has: of the state and the music, of the screens, the input words and the frame, and of the samples.
private enum{ ofState=32, ofFrame=64, ofSamples=16 }

final class Steps{
	private Interpreter it;
	private long count; // steps so far
	private string directory;

	/// Take the program from a directory, and what is compiled of it.
	this(string directory){
		this.directory=directory;
		it=new Interpreter(Program.load(buildPath(directory,"program")));
		const library=buildPath(directory,"compiled.so");
		if(exists(library)) it.use(library);
	}

	/// What the function gives for this, with `frame` integers for the frame and `samples` for the sound.
	Result step(Result,State,Music,Screens,Inputs)(const State state,const Music music,const Screens screens,const Inputs inputs,size_t frame,size_t samples){
		long at=0;
		put(state,ofState,at);
		put(music,ofState,at);
		put(screens,ofFrame,at);
		put(inputs,ofFrame,at);
		it.run();
		count++;
		Result next;
		next.f0=take(state,ofState,at);
		next.f1=take(music,ofState,at);
		next.f2=take(screens,ofFrame,at);
		next.f3=take(new typeof(next.f3)(frame),ofFrame,at);
		next.f4=take(new typeof(next.f4)(samples),ofSamples,at);
		clearAll(0,at);
		return next;
	}

	/// For tools/circuits.py: what has been counted.
	void save(string file){ it.counts.save(file); }
	/// The same after a game, if so much of it had to be interpreted that it would be worth it to compile that, too.
	void saveNews(){
		const known=buildPath(directory,"counts");
		if(!exists(known)||!count) return;
		const all=Counts.load(known), news=buildPath(directory,"news");
		if(it.interpreted/count*50<all.steps.sum/all.runs) return;
		if(exists(news)) it.counts.add(Counts.load(news));
		it.counts.save(news);
	}
}

private:

void put(T)(const T value,int width,ref long at){
	static if(is(T==struct)) foreach(part;value.tupleof) put(part,width,at);
	else static if(is(T:ulong)){
		if(value) turn(at,width,cast(ulong)value<<64-width>>64-width);
		at+=width;
	}else foreach(each;value) put(each,width,at);
}
/// The value that is there, of the shape of another one.
auto take(T)(const T shape,int width,ref long at){
	static if(is(T==struct)){
		T value;
		foreach(i,part;shape.tupleof) value.tupleof[i]=take(part,width,at);
		return value;
	}else static if(is(T:ulong)){
		const bits=load(at,width);
		at+=width;
		static if(is(T==bool)) return bits!=0; else return cast(T)(cast(long)(bits<<64-width)>>64-width);
	}else{
		auto value=new Unqual!(typeof(shape[0]))[shape.length];
		foreach(ref each;value) each=take(each,width,at);
		return value;
	}
}

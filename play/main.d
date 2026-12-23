// SPDX-License-Identifier: GPL-2.0-or-later
//
// Doom in a window. This is the caller of the pure function in src/doom.slq, and has
// what is not the game's business: the clock, the keys, the mouse, and the saved games.
module main;

import game, keys, window;
import core.thread: Thread;
import core.time: MonoTime, nsecs;
import std.algorithm, std.array, std.conv, std.exception, std.format, std.getopt, std.path, std.range, std.stdio, std.string;
import std.file: exists, FileException, mkdirRecurse, read, readText, write;

enum tic=nsecs(1_000_000_000/35);
/// A hash that differs between builds whose states are not the same thing (tools/play.py).
enum identity=import("identity");

struct Options{
	bool fullscreen, silent, noMouse, noVert, digests;
	double acceleration=Controls.init.acceleration;
	int threshold=Controls.init.threshold;
	string saves, record, replay;
}

/// The saved games. A copy of a state is all that it takes to keep one; if there is a
/// directory for them, they are written there for the next time. In it, those that fit
/// this build have one of their own, so that others, such as those with another WAD,
/// keep theirs.
struct Slots{
	private enum header="A saved game of Doom in Silq "~identity~"\n";
	private State[slotCount] kept;
	private string directory;

	this(ref Game game,string directory){
		if(directory.length) this.directory=buildPath(directory,identity);
		if(directory.length) foreach(slot;0..slotCount) if(exists(file(slot))){
			auto data=cast(const(ubyte)[])read(file(slot));
			const size=numbers(game.state).length*int.sizeof;
			if(!data.startsWith(header.representation)||data.length!=header.length+size){
				stderr.writeln(file(slot)," is from another build of the game");
				continue;
			}
			auto list=cast(const(int)[])data[header.length..$].dup;
			kept[slot]=withNumbers(game.state,list);
			game.offer(kept[slot],slot);
		}
	}
	private string file(int slot){ return buildPath(directory,format("doom%s.save",slot)); }

	/// Do what a step has asked for. The result is whether to go on.
	bool serve(ref Game game){
		const request=game.request;
		if(request>=Request.load) game.restore(kept[request-Request.load]);
		else if(request>=Request.save){
			const slot=request-Request.save;
			kept[slot]=game.state;
			if(directory.length) try{
				mkdirRecurse(directory);
				write(file(slot),header.representation~cast(const(ubyte)[])numbers(game.state));
			}catch(FileException e) stderr.writeln("This saved game is gone when the program ends: ",e.msg);
		}
		return request!=Request.quit;
	}
}

/// Input words in the notation of tools/preview.py, such as 1*35,17*8.
ulong[] wordsOf(string list){
	ulong[] words;
	foreach(part;list.strip.splitter(',')){
		auto run=part.findSplit("*");
		words~=run[0].to!ulong.repeat(run[1].length?run[2].to!size_t:1).array;
	}
	return words;
}
string listOf(const ulong[] words){ return words.group.map!(run=>run[1]>1?text(run[0],"*",run[1]):text(run[0])).join(",")~"\n"; }

/// How long the steps have taken.
struct Times{
	private double[] steps; // in ms
	void step(ref Game game,ulong input){
		const begin=MonoTime.currTime;
		game.step(input);
		steps~=(MonoTime.currTime-begin).total!"usecs"/1000.0;
	}
	void report(){
		if(!steps.length) return;
		const late=steps.count!(each=>each>1000.0/35);
		steps.sort();
		stderr.writefln("%s steps of %.1f ms on average, 99 of 100 below %.1f ms, the slowest %.1f ms; %s took longer than a tic",
			steps.length,steps.sum/steps.length,steps[$*99/100],steps[$-1],late);
	}
}

/// Play in a window, with the input words of a recording if there is one, or else with
/// keyboard and mouse. All words are added to a list.
void play(ref Game game,ref Slots slots,const ref Options options,const ulong[] recording,ref ulong[] words){
	auto window=Window(game.width,game.height,options.fullscreen);
	auto speaker=options.silent?Speaker.init:Speaker(game.samples,tic);
	auto controls=Controls(noMouse: options.noMouse, noVert: options.noVert, acceleration: options.acceleration, threshold: options.threshold);
	Times times;
	scope(exit) times.report();
	auto due=MonoTime.currTime;
	void wait(){
		const now=MonoTime.currTime;
		if(now<due) Thread.sleep(due-now);
		else if(now-due>4*tic) due=now; // do not try to make up for it
	}
	while(true){
		if(!window.events(controls)||options.replay.length&&words.length==recording.length) break;
		if(options.replay.length) words~=recording[words.length];
		else{
			if(!options.noMouse) window.hold(game.usesMouse);
			words~=controls.word(game.keysFor);
		}
		times.step(game,words[$-1]);
		// The frames come at regular times, however long each has taken.
		wait();
		window.show(game.frame);
		due+=tic+speaker.play(game.sound);
		if(!slots.serve(game)){
			// The original lets its last sound end.
			if(speaker.works) foreach(i;0..52){
				game.step(0);
				wait();
				due+=tic+speaker.play(game.sound);
			}
			break;
		}
	}
}

/// Play a recording as fast as it goes, and print digests of the level, of the whole
/// state, of the frame and of the samples for each step, as src/replay.slq has them.
void printDigests(ref Game game,ref Slots slots,const ulong[] recording){
	Times times;
	foreach(count,input;recording){
		times.step(game,input);
		const going=slots.serve(game);
		writefln("%s %(%08x %) %08x %08x",count+1,game.digests[],digest(game.frame),digest(game.sound));
		if(!going) break;
	}
	times.report();
}

int main(string[] arguments){
	Options options;
	try{
		auto help=arguments.getopt(
			"fullscreen","fill the screen from the start (Alt+Enter changes it)",&options.fullscreen,
			"no-sound","keep quiet",&options.silent,
			"no-mouse","leave the mouse alone",&options.noMouse,
			"novert","let the mouse only turn, and not walk forward and back",&options.noVert,
			"mouse-threshold",format("how far the mouse can move in a tic until more of it counts more (default: %s)",options.threshold),&options.threshold,
			"mouse-acceleration",format("how many times it counts then (default: %s)",options.acceleration),&options.acceleration,
			"saves","directory for the saved games of all builds (default: saves, or none with a recording)",&options.saves,
			"record","write the input words to this file",&options.record,
			"replay","take the input words from this file instead of keyboard and mouse",&options.replay,
			"digests","with --replay: open no window, and print digests of what each step gives",&options.digests,
		);
		if(help.helpWanted){
			defaultGetoptPrinter("Doom in Silq",help.options);
			return 0;
		}
		enforce(arguments.length==1,"unknown argument "~arguments[$-1]);
		enforce(!options.digests||options.replay.length,"--digests is for --replay");
		enforce(options.threshold>=0&&options.acceleration>=0,"the mouse can only be made faster or slower");
		if(!options.saves.length&&!options.record.length&&!options.replay.length) options.saves="saves";
		const recording=options.replay.length?wordsOf(readText(options.replay)):null;
		auto game=Game.start();
		auto slots=Slots(game,options.saves);
		if(options.digests) printDigests(game,slots,recording);
		else{
			ulong[] words;
			scope(exit) if(options.record.length) write(options.record,listOf(words));
			play(game,slots,options,recording,words);
		}
		return 0;
	}catch(Exception e){
		stderr.writeln("doom: ",describe(e));
		return 1;
	}
}

// SPDX-License-Identifier: GPL-2.0-or-later
//
// Doom in a window. This is the caller of the pure function in src/doom.slq, and has
// what is not the game's business: the clock, the keys, the mouse, the network, and the
// saved games.
module main;

import game, net, settings, terminal, window;
import keys: Controls, For;
import core.thread: msecs, Thread;
import core.time: Duration, MonoTime, nsecs;
import std.algorithm, std.array, std.conv, std.exception, std.format, std.getopt, std.path, std.range, std.stdio, std.string;
import std.file: exists, FileException, mkdirRecurse, read, readText, write;
import std.datetime.systime: Clock;
import std.random: uniform;

enum tic=nsecs(1_000_000_000/35);
/// A hash that differs between builds whose states are not the same thing, and one that
/// differs between those that make something else of a state (tools/play.py).
enum identity=import("identity"), rules=import("rules");

struct Options{
	bool fullscreen, silent, noMouse, noVert, noPad, noTextScreen, digests;
	double acceleration=-1; // as in the settings
	int threshold=-1; // ditto
	string saves, config, record, replay;
	// Of a network game.
	int host, skill=3, player, delay, load, deathmatch, minutes;
	bool respawn, fast, noMonsters;
	ushort port=usualPort;
	string join, map;

	bool together()const{ return host||join.length; }
}

/// The saved games. A copy of a state is all that it takes to keep one; if there is a
/// directory for them, they are written there for the next time. In it, those that fit
/// this build have one of their own, so that others, such as those with another WAD,
/// keep theirs. Network games are apart.
struct Slots{
	private enum header="A saved game of Doom in Silq "~identity~"\n";
	private State[slotCount] kept;
	private bool[slotCount] full;
	private string directory;

	this(ref Game game,string directory,bool together){
		if(!directory.length) return;
		this.directory=together?buildPath(directory,identity,"together"):buildPath(directory,identity);
		foreach(slot;0..slotCount) if(exists(file(slot))){
			auto data=cast(const(ubyte)[])read(file(slot));
			const size=numbers(game.state).length*int.sizeof;
			if(!data.startsWith(header.representation)||data.length!=header.length+size){
				stderr.writeln(file(slot)," is from another build of the game");
				continue;
			}
			auto list=cast(const(int)[])data[header.length..$].dup;
			kept[slot]=withNumbers(game.state,list);
			full[slot]=true;
			if(!together) game.offer(kept[slot],slot);
		}
	}
	private string file(int slot){ return buildPath(directory,format("doom%s.save",slot)); }

	/// Go on with a network game that has been saved.
	void resume(ref Game game,int slot){
		enforce(slot>=0&&slot<slotCount&&full[slot],"there is no such saved game in "~directory);
		game.resume(kept[slot]);
	}

	/// One step, with the saved game that it wants to load.
	void step(ref Game game,const ulong[] words){
		game.step(words);
		const slot=game.request-Request.load;
		if(slot>=0&&slot<slotCount&&full[slot]) game.stepFrom(kept[slot]);
	}
	/// Do what a step has asked for otherwise. The result is whether to go on.
	bool serve(ref Game game){
		const request=game.request;
		if(request>=Request.save&&request<Request.load){
			const slot=request-Request.save;
			kept[slot]=game.savedGame;
			full[slot]=true;
			if(directory.length) try{
				mkdirRecurse(directory);
				write(file(slot),header.representation~cast(const(ubyte)[])numbers(kept[slot]));
			}catch(FileException e) stderr.writeln("This saved game is gone when the program ends: ",e.msg);
		}
		return request!=Request.quit;
	}
}

/// The input words of a run, for each step one for each player. As text these are runs of
/// steps, such as 1*35,17*8 in the notation of tools/preview.py, or 1/0*35 for two players.
/// Before that, a network game has a line with its map and skill level, and after those, if
/// there is anything to say about them, the kind of deathmatch, options and minutes.
struct Recording{
	string map; /// Of a network game.
	int skill;
	int[3] rules;
	ulong[][] steps;

	static Recording parse(string text){
		Recording found;
		text=text.strip;
		if(text.startsWith("together ")){
			const line=text.findSplit("\n"), start=line[0].split;
			enforce(start.length==3||start.length==6,"this is no recording");
			found.map=start[1];
			found.skill=start[2].to!int;
			foreach(i,each;start[3..$]) found.rules[i]=each.to!int;
			text=line[2];
		}
		foreach(part;text.strip.splitter(',')){
			const run=part.findSplit("*");
			auto words=run[0].splitter('/').map!(to!ulong).array;
			enforce(!found.steps.length||words.length==found.steps[0].length,"this is no recording");
			foreach(i;0..run[1].length?run[2].to!size_t:1) found.steps~=words;
		}
		enforce(!found.steps.length||found.steps[0].length==1||found.map.length,"this is no recording");
		return found;
	}
	string toString()const{
		const list=steps.group.map!(run=>format("%-(%s/%)%s",run[0],run[1]>1?text("*",run[1]):"")).join(",")~"\n";
		return map.length?format("together %s %s%s\n",map,skill,rules==[0,0,0]?"":format("%( %s%)",rules[]))~list:list;
	}
}

/// How long the steps have taken.
struct Times{
	private double[] steps; // in ms
	private size_t cut; // in how many something was missing in the view
	void step(ref Game game,ref Slots slots,const ulong[] words){
		const begin=MonoTime.currTime;
		slots.step(game,words);
		steps~=(MonoTime.currTime-begin).total!"usecs"/1000.0;
		cut+=game.isCut;
	}
	void report(){
		if(!steps.length) return;
		const late=steps.count!(each=>each>1000.0/35);
		steps.sort();
		stderr.writefln("%s steps of %.1f ms on average, 99 of 100 below %.1f ms, the slowest %.1f ms; %s took longer than a tic",
			steps.length,steps.sum/steps.length,steps[$*99/100],steps[$-1],late);
		if(cut) stderr.writefln("in %s frames something was missing; a build with a larger VIEW_ROOM (--view-room) has more room for that",cut);
	}
}

/// The time in ms since the program has started.
long now(){
	static MonoTime start;
	if(start==MonoTime.init) start=MonoTime.currTime;
	return (MonoTime.currTime-start).total!"msecs";
}

/// Wait for the players of a network game, and start it for the one who is here.
Link meet(ref Game game,ref Slots slots,const ref Options options){
	enforce(game.seats>1,"this build is for one player: tools/play.py makes others with --players, and make play with PLAYERS");
	enforce(!options.host||!options.join.length,"nobody can be the host and join another one");
	const build=rules~(options.load?format(" %08x",resumed(game,slots,options.load-1)):"");
	Link link;
	bool delegate() ready;
	if(options.join.length){
		auto guest=new Guest(new Internet(options.join),build,uniform!uint,options.player?options.player-1:0);
		int missing=-1;
		bool complained;
		ready={
			const done=guest.ready(now);
			enforce(!guest.refusal.length,guest.refusal);
			if(guest.missing!=missing){
				missing=guest.missing;
				stderr.writefln("this is player %s, and %s",guest.seat+1,missing?format("%s missing",missing):"all are there");
			}else if(missing<0&&now>3000&&!complained){
				complained=true;
				stderr.writefln("%s does not answer yet",options.join);
			}
			return done;
		};
		link=guest;
	}else{
		enforce(options.host<=game.seats,format("this build is for up to %s players",game.seats));
		enforce(!options.load||options.host==game.players,format("this is a game of %s players",game.players));
		const map=options.map.length?game.maps.countUntil(options.map.toUpper):0;
		enforce(map>=0,format("there is no map %s in this build, but %-(%s, %)",options.map,game.maps));
		enforce(options.skill>=1&&options.skill<=5,"there are five skill levels, from 1 to 5");
		enforce(options.delay>=0&&options.delay<=35,"a delay is a number of tics up to 35");
		enforce(options.deathmatch>=0&&options.deathmatch<=2,"there are two kinds of deathmatches, 1 and 2");
		enforce(options.minutes>=0&&options.minutes<=1_000_000&&(!options.minutes||options.deathmatch),"--timer has the minutes for a level of a deathmatch");
		auto host=new Host(new Internet(options.port),build,Rules(
			cast(int)map,options.skill,options.host,options.delay,options.deathmatch,options.respawn|options.fast<<1|options.noMonsters<<2,options.minutes,
		),uniform!uint);
		host.told=(text)=>stderr.writeln(text);
		if(options.host>1) stderr.writefln("waiting for %s to join this computer on port %s",options.host-1,options.port);
		ready=()=>host.ready(now);
		link=host;
	}
	while(!ready()) Thread.sleep(2.msecs);
	enforce(link.rules.map<game.maps.length&&link.rules.players<=game.seats,"the host plays something that this build does not have");
	game.seat=link.seat;
	const rules=link.rules;
	if(!options.load) game.together(rules.map,rules.skill,rules.players,[rules.deathmatch,rules.options,rules.minutes]);
	return link;
}
/// Start a network game that has been recorded, for one of its players.
void watch(ref Game game,const ref Recording recording,int seat){
	const map=game.maps.countUntil(recording.map);
	enforce(map>=0&&recording.steps.length&&recording.steps[0].length<=game.seats,"this recording is for another build");
	const players=cast(int)recording.steps[0].length;
	enforce(seat<players,format("there are only %s players",players));
	game.together(cast(int)map,recording.skill,players,recording.rules);
	game.seat=seat;
}
/// Take the state of a saved game, and tell which one that is.
private uint resumed(ref Game game,ref Slots slots,int slot){
	slots.resume(game,slot);
	return game.common;
}

/// Where the words of the steps come from: from a player here, and in a network game also
/// from the others, or from a recording.
struct Words{
	private Link link;
	private const(ulong[])[] recorded; // of the player here, or of all
	private bool replays;
	Recording kept; /// All words so far.
	bool together()const{ return link||kept.map.length; } /// Whether this is a network game.

	this(Link link,const ref Recording recording,bool replays){
		this.link=link;
		this.recorded=recording.steps;
		this.replays=replays;
	}
	/// Whether nothing is left of a recording.
	bool over()const{ return replays&&kept.steps.length==recorded.length; }
	/// For how many steps after the next one a word of the player here waits.
	int delay()const{ return link?link.rules.delay:0; }

	/// The words of the next step, given what the player here does now. While they are not there yet,
	/// it does something else; if that gives false, there are none.
	const(ulong)[] next(lazy ulong here,scope bool delegate() meanwhile){
		const step=kept.steps.length;
		const own=replays?recorded[step]:[here];
		if(link){
			link.put(own[0]);
			for(link.pump(now);link.sets.length<=step;link.pump(now)){
				if(!meanwhile()) return null;
				Thread.sleep(1.msecs);
			}
			kept.steps~=link.sets[step].dup;
		}else kept.steps~=own.dup;
		return kept.steps[$-1];
	}
	/// Some time passes, but not much in a network game, where others may need something.
	void rest(Duration most){
		if(link) link.pump(now);
		Thread.sleep(link?min(most,1.msecs):most);
	}
	/// Notice after a step whether all is well with a network game.
	void after(ref Game game){
		if(link&&kept.steps.length%35==0) link.check(cast(uint)kept.steps.length,game.common);
		auto guest=cast(Guest)link;
		if(guest&&guest.lost&&!told){
			told=true;
			stderr.writeln(guest.refusal.length?guest.refusal:"the host does not answer any more","; the game goes on without the others");
		}
	}
	private bool told;

	/// The player here is leaving. Others need the host for as long as they play.
	void leave(){
		if(!link) return;
		link.leave(now);
		auto host=cast(Host)link;
		if(!host||!host.needed) return;
		stderr.writeln("the others go on; until they have left too, this program sends their words around");
		while(host.needed){
			host.relay(now);
			Thread.sleep(1.msecs);
		}
	}
}

/// A name for a saved game, for whoever has no keyboard.
string nameOfNow(){
	const now=Clock.currTime;
	return format("%s %s %02d:%02d",now.month.to!string.toUpper,now.day,now.hour,now.minute);
}

/// Play in a window, with the input words of a recording if there is one, or else with
/// keyboard, mouse and gamepad.
void play(ref Game game,ref Slots slots,const ref Options options,ref Settings settings,ref Words words){
	const noMouse=options.noMouse||!settings.mouse, starts=options.fullscreen||settings.full;
	auto window=Window(game.width,game.height,starts,settings.pad&&!options.noPad);
	scope(exit) if(window.fills!=starts) settings.full=window.fills;
	auto speaker=options.silent?Speaker.init:Speaker(game.samples,tic);
	auto controls=Controls(
		bindings: settings.bindings, macros: settings.macros, noMouse: noMouse, noVert: options.noVert||settings.noVert, alwaysRun: settings.alwaysRun,
		acceleration: options.acceleration<0?settings.acceleration:options.acceleration, threshold: options.threshold<0?settings.threshold:options.threshold,
		delay: words.delay, chats: words.together, weapon: &game.weapon, counting: &game.countingKeys, nameLength: &game.nameLength, newName: ()=>nameOfNow,
	);
	// The first word says which options the player has, if they are not the usual ones.
	ulong first=settings.options!=game.options?settings.options:0;
	Times times;
	scope(exit) times.report();
	auto due=MonoTime.currTime;
	void wait(){
		for(auto time=MonoTime.currTime;time<due;time=MonoTime.currTime) words.rest(due-time);
		const late=MonoTime.currTime-due;
		if(late>4*tic) due+=late; // do not try to make up for it
	}
	ulong here(){
		scope(exit) first=0;
		if(first) return first;
		const what=game.keysFor;
		if(!noMouse) window.hold(game.usesMouse);
		window.write(what==For.typing,controls);
		return controls.word(what);
	}
	while(window.events(controls)&&!words.over){
		const step=words.next(here,()=>window.events(controls));
		if(!step) break;
		times.step(game,slots,step);
		words.after(game);
		// The frames come at regular times, however long each has taken.
		wait();
		window.show(game.frame);
		due+=tic+speaker.play(game.sound);
		if(!slots.serve(game)){
			// The original lets its last sound end, but not in a network game.
			if(speaker.works&&!words.together) foreach(i;0..52){
				game.step(0);
				wait();
				due+=tic+speaker.play(game.sound);
			}
			break;
		}
	}
}

/// Play a recording as fast as it goes, and print digests of the level, of the whole
/// state, of the frame and of the samples for each step, as src/replay.slq has them. In a
/// network game the first two are one of what all computers have in common.
void printDigests(ref Game game,ref Slots slots,ref Words words){
	Times times;
	while(!words.over){
		const step=words.next(0,()=>true);
		times.step(game,slots,step);
		words.after(game);
		const going=slots.serve(game);
		const uint[2] state=words.together?[game.common,game.common]:game.digests;
		writefln("%s %(%08x %) %08x %08x",words.kept.steps.length,state[],digest(game.frame),digest(game.sound));
		if(!going) break;
	}
	times.report();
}

version(Circuit){
	import steps: Steps;

	/// Go through a recording, and run every `each`th step as a circuit, too, those with the numbers `part` of `parts`. This is how it is known what there
	/// is to do in the circuit, and that it does the same as the function. Here, a word with its last bit says that the level is over.
	void rehearse(ref Game game,ref Slots slots,ref Words words,Steps circuit,int each,int part,int parts){
		for(int n=0;!words.over;n++){
			const word=words.next(0,()=>true)[0];
			if(word>>63) game.leave();
			slots.step(game,[word<<1>>1]);
			if(n%each==0&&n/each%parts==part) try game.compare(circuit); catch(Exception e) throw new Exception(format("step %s: %s",n,e.msg));
			if(!slots.serve(game)) break;
		}
	}
}

/// What is not used any more goes less often if there may be four times as much memory as what is in use needs, instead of twice.
extern(C) __gshared string[] rt_options=["gcopt=heapSizeFactor:4"];

int main(string[] arguments){
	Options options;
	try{
		version(Circuit){
			// tools/circuits.py gives these: where the circuit is, and if it is only to be tried out, with --replay, where the counts go, and which steps
			// to take.
			string directory, counts, share;
			if(arguments.getopt(std.getopt.config.passThrough,"circuit",&directory,"counts",&counts,"share",&share).helpWanted) arguments~="--help";
		}
		auto help=arguments.getopt(
			"fullscreen","fill the screen from the start (Alt+Enter changes it)",&options.fullscreen,
			"no-sound","keep quiet",&options.silent,
			"no-mouse","leave the mouse alone",&options.noMouse,
			"novert","let the mouse only turn, and not walk forward and back",&options.noVert,
			"mouse-threshold",format("how far the mouse can move in a tic until more of it counts more (default: %s)",Settings.init.threshold),&options.threshold,
			"mouse-acceleration",format("how many times it counts then (default: %s)",Settings.init.acceleration),&options.acceleration,
			"no-joystick","leave gamepads alone",&options.noPad,
			"host","wait for others, and play together with so many players in all",&options.host,
			"join","play together on the computer with this name or address, which can end with a colon and a port",&options.join,
			"port",format("with --host: the UDP port where the others join (default: %s)",usualPort),&options.port,
			"map","with --host: where to start (default: the first map)",&options.map,
			"skill","with --host: the skill level, from 1 to 5 (default: 3)",&options.skill,
			"deathmatch","with --host: play against each other, with 1 so that weapons stay where they are, or with 2 so that all items come back",&options.deathmatch,
			"timer","with --deathmatch: so many minutes for each level",&options.minutes,
			"respawn","with --host: dead monsters come back",&options.respawn,
			"fast","with --host: demons and some shots are faster, and monsters shoot more often",&options.fast,
			"no-monsters","with --host: there are none",&options.noMonsters,
			"delay","with --host: tics from a key to what it does; all have to wait for each other (default: as many as the network needs)",&options.delay,
			"player","with --join: be this player if possible, from 2 to 4; with a recording of several players: look through the eyes of this one",&options.player,
			"load","with --host and --join: go on with the network game that all have saved in this place, from 1 to 6",&options.load,
			"no-text-screen","do not leave the text of the original behind, which otherwise goes to the terminal at the end",&options.noTextScreen,
			"saves","directory for the saved games of all builds (default: saves, or none with a recording)",&options.saves,
			"config","file for what stays from one run to the next, such as the options and what keys do (default: default.cfg in the directory for the saved games)",&options.config,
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
		enforce(options.threshold>=-1&&(options.acceleration>=0||options.acceleration==-1),"the mouse can only be made faster or slower");
		enforce(!options.load||options.together,"--load is for network games; others are loaded in the menu");
		enforce(!options.load||!options.record.length,"what goes on from a saved game cannot be recorded");
		if(!options.saves.length&&!options.record.length&&!options.replay.length) options.saves="saves";
		now();
		const recording=options.replay.length?Recording.parse(readText(options.replay)):Recording.init;
		if(!options.config.length&&options.saves.length) options.config=buildPath(options.saves,"default.cfg");
		auto game=Game.start();
		auto settings=Settings(game.options);
		const before=options.config.length&&exists(options.config)?readText(options.config):null;
		settings.read(before,(text)=>stderr.writeln(options.config,": ",text));
		auto slots=Slots(game,options.saves,options.together||recording.map.length);
		Link link;
		if(options.together){
			enforce(!recording.map.length,"this recording has the words of all players");
			link=meet(game,slots,options);
		}else if(recording.map.length) watch(game,recording,max(options.player-1,0));
		auto words=Words(link,recording,options.replay.length>0);
		words.kept=Recording(recording.map,recording.skill,recording.rules);
		if(link){
			const rules=link.rules;
			words.kept=Recording(game.maps[rules.map],rules.skill,[rules.deathmatch,rules.options,rules.minutes]);
		}
		scope(exit) if(options.record.length) write(options.record,words.kept.toString);
		version(Circuit){
			enforce(directory.length&&game.seats==1,"this program is for a circuit, and for one player");
			auto steps=new Steps(directory);
			if(counts.length){
				const numbers=share.splitter('/').map!(to!int).array;
				rehearse(game,slots,words,steps,numbers[0],numbers[1],numbers[2]);
				steps.save(counts);
				return 0;
			}
			game.circuit=steps;
			scope(success) steps.saveNews();
		}
		if(options.digests) printDigests(game,slots,words);
		else{
			play(game,slots,options,settings,words);
			settings.options=game.options;
			// What a recording has had is nobody's choice.
			const after=settings.toString;
			if(options.config.length&&!options.replay.length&&after!=before) try{
				mkdirRecurse(options.config.absolutePath.dirName);
				write(options.config,after);
			}catch(FileException e) stderr.writeln("The settings are gone when the program ends: ",e.msg);
		}
		words.leave();
		if(!options.digests&&!options.noTextScreen&&settings.textScreen) stdout.leave(Game.textScreen);
		return 0;
	}catch(Exception e){
		stderr.writeln("doom: ",describe(e));
		return 1;
	}
}

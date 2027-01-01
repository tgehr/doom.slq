// SPDX-License-Identifier: GPL-2.0-or-later
//
// Runs circuits that do nothing but compute, which are written in OpenQASM by `hqir --qasm --experimental-loops`, on one basis state.
module circuit.main;

import circuit.compiler: Pace, sourceOf;
import circuit.flow: Flow;
import circuit.interpreter: Counts, Interpreter;
import circuit.parts: Layout;
import circuit.program;
import circuit.qubits: bit, bits, clearAll, page, touched, turnBit;
import circuit.reader: readProgram;
import core.time: MonoTime;
import std.algorithm: all, count, map, max, min, splitter;
import std.array: array, appender;
import std.conv: text, to;
import std.exception: enforce;
import std.file: exists, readText, remove, write;
import std.getopt: defaultGetoptPrinter, getopt;
import std.path: buildPath;
import std.range: iota;
import std.stdio: stderr, writefln;
import std.string: strip;

enum usage="circuit read CIRCUIT.qasm PROGRAM           read a circuit, and write it as a program for the other commands
circuit run PROGRAM                         run it
circuit compile PROGRAM DIRECTORY COUNTS…   write D modules there, compiled0.d and so on, for what has been counted in some steps, and the files
                                            program, without what is of no use for that, and counts, with all counts together, for that one;
                                            there can also be counts of steps that have been run with what is compiled already

Options:";

int main(string[] arguments){
	string given, wanted, result, library, counts;
	long first=-1;
	int steps=1, tries=1, least=32, most=500;
	double often=16, once=0.05;
	bool plain;
	string modules="1,1,1";
	string[] rest;
	try{
		auto help=arguments.getopt(
			"plain","read: have everything done as it is in the circuit, which takes longer",&plain,
			"in","run: a file with a 0 or a 1 for each of the first qubits; the others are |0⟩",&given,
			"want","run: compare the first qubits after the last step with those of this file, and the others with |0⟩",&wanted,
			"out","run: write the first qubits after the last step to this file",&result,
			"first","run: how many these are (default: all)",&first,
			"steps","run: how many times, each time from the start (default: 1)",&steps,
			"tries","run: how many calls that should do nothing to try for each subroutine of a plain program (default: 1)",&tries,
			"least","run: how many statements undoing something takes at least if what was there is kept instead (default: 32)",&least,
			"library","run: what has been compiled and linked",&library,
			"counts","run: add to this file what there is to know for compiling",&counts,
			"rest","compile: counts of steps that have run with what is compiled for the others, so that only the rest has been counted",&rest,
			"modules","compile: how many for what runs often, for what runs about once in a step, and for the rest (default: 1,1,1)",&modules,
			"often","compile: how many times in a step is often, on average for the statements of a subroutine (default: 16)",&often,
			"once","compile: how many times in a step is about once (default: 0.05)",&once,
			"most","compile: how many statements a subroutine may have for each time that it has run, or it is left out (default: 500)",&most,
		);
		if(help.helpWanted||arguments.length<2){ defaultGetoptPrinter(usage,help.options); return arguments.length<2&&!help.helpWanted; }
		const begin=MonoTime.currTime;
		double seconds(){ return (MonoTime.currTime-begin).total!"usecs"/1e6; }
		switch(arguments[1]){
			case "read":
				enforce(arguments.length==4,"read takes a circuit and the name of a file for the program");
				const program=readProgram(arguments[2],plain);
				program.save(arguments[3]);
				stderr.writefln("%s subroutines and %s qubits read in %.1f s",program.main,program.qubits,seconds);
				return 0;
			case "run":
				enforce(arguments.length==3,"run takes a program");
				return run(Program.load(arguments[2]),given,wanted,result,first,steps,tries,least,library,counts);
			case "compile":
				enforce(arguments.length>4,"compile takes a program, a directory and files with counts");
				auto counted=Counts.load(arguments[4]);
				foreach(file;arguments[5..$]) counted.add(Counts.load(file));
				foreach(file;rest) counted.add(Counts.load(file),true);
				const numbers=modules.splitter(',').map!(to!int).array;
				enforce(numbers.length==3&&numbers.all!(x=>x>0),"--modules takes three numbers");
				const n=compile(Program.load(arguments[2]),counted,arguments[3],numbers[0..3],often,once,most);
				stderr.writefln("%s subroutines written in %.1f s",n,seconds);
				return 0;
			default: throw new Exception("what is "~arguments[1]~"? circuit --help lists what there is");
		}
	}catch(Exception e){ stderr.writeln("circuit: ",e.msg); return 1; }
}

private int run(Program program,string given,string wanted,string result,long first,int steps,int tries,int least,string library,string counts){
	auto it=new Interpreter(program);
	it.tries=tries;
	it.least=least;
	if(library.length) stderr.writefln("%s subroutines are compiled",it.use(library));
	string digits(string file){
		auto found=readText(file).strip;
		enforce(!found.count!(c=>c!='0'&&c!='1'),file~" has something else than 0 and 1");
		return found;
	}
	const start=given.length?digits(given):null;
	foreach(_;0..steps){
		clearAll(0,program.qubits);
		foreach(k,c;start) if(c=='1') turnBit(k,1);
		const begin=MonoTime.currTime;
		it.run();
		stderr.writefln("a step of %.1f ms, with %s statements that are not compiled",(MonoTime.currTime-begin).total!"usecs"/1000.0,it.interpreted);
		it.interpreted=0;
	}
	if(counts.length){
		if(exists(counts)) it.counts.add(Counts.load(counts));
		it.counts.save(counts);
	}
	if(result.length){
		auto all=appender!string;
		foreach(k;0..first<0?program.qubits:first) all~=bit(k)?'1':'0';
		write(result,all[]~"\n");
	}
	if(!wanted.length) return 0;
	const want=digits(wanted);
	const wrong=iota(want.length).count!(k=>bit(k)!=(want[k]=='1')), end=(want.length+63)/64;
	long others=iota(want.length,min(64*end,program.qubits)).count!(k=>bit(k)!=0);
	foreach(k;0..(program.qubits>>page)+1) if(touched[k]) others+=iota(max(end,k<<page-6),min(k+1<<page-6,program.qubits/64+1)).count!(w=>bits[w]!=0);
	writefln("%s of %s qubits are wrong%s",wrong,want.length,others?", and others are not |0⟩":"");
	return wrong||others;
}

private size_t compile(Program program,Counts counts,string directory,const int[3] modules,double often,double once,int most){
	const flow=Flow(program,counts);
	// Not in place of a file that is in use.
	foreach(name;["program","counts"]) if(exists(buildPath(directory,name))) remove(buildPath(directory,name));
	auto layout=new Layout(program,counts,flow,most);
	program.free=layout.free;
	program.save(buildPath(directory,"program"));
	counts.save(buildPath(directory,"counts"));
	// What runs often is called often, or has loops. What a step needs once may not be needed in all of them.
	auto paces=new Pace[program.subroutines.length];
	foreach(k,body;layout.bodies){
		const times=double(max(counts.times[k],counts.steps[k]/max(body.length,1)))/counts.runs;
		paces[k]=times>=often?Pace.often:times>=once?Pace.once:Pace.seldom;
	}
	foreach(k,source;sourceOf(layout,paces,modules)) write(buildPath(directory,text("compiled",k,".d")),source);
	return layout.shapes.count!(s=>s.isCompiled);
}

// SPDX-License-Identifier: GPL-2.0-or-later
//
// Programs of OpenQASM as `hqir --qasm --experimental-loops` writes them, for a simulator of one basis state: subroutines with gates
// on ranges of qubits, loops and calls.
module circuit.program;

import std.array: appender;
import std.exception: enforce;
import std.stdio: File;

/// Qubits of a parameter. In round `i` of the loop around it, they start at `at+step*i`.
struct Place{
	long at, len;
	int step, reg;

	/// All qubits that it is in some round of a loop.
	Place over(long rounds)const{
		const last=at+step*(rounds-1);
		return last<at?Place(last,at-last+len,0,reg):Place(at,last-at+len,0,reg);
	}
	bool overlaps(const Place other)const{ return reg==other.reg&&at<other.at+other.len&&other.at<at+len; }
}

enum What: ubyte{
	flip, swap, // with the controls first
	call, // `counts` places for each parameter
	clear, // set qubits to 0 that would get there; this is never in a loop
	loop, end, // whichever way a loop goes in the program, it goes from round 0 on here
	// Before a statement that is undone by the one between the other two of these, or the same of loops. `places` of `before` are what the
	// statement changes, so that this can be kept, and those of `undo` where it would have to be put back then, as many qubits in as many
	// places. `rounds` is the number of the pair in the program.
	before, undo, undone,
	ret,
}

struct Statement{
	What what;
	ubyte controls;
	ubyte ones; // which controls have to be 1, and not 0
	bool flag; // of a call and of `ret`: look whether `t` is |0⟩
	bool isAfterOthers; // of a call, for flow.d: its results are where something has to be undone before
	int callee;
	long rounds; // of a loop
	Place[] places;
	uint[] counts;
	size_t at; // where it is in the code of the program

	/// What is given for a parameter of a call.
	inout(Place)[] argument(size_t k)inout{
		size_t first=0;
		foreach(n;counts[0..k]) first+=n;
		return places[first..first+counts[k]];
	}
}

/// What a subroutine does with a parameter: only look at it, add to it what does not depend on it, or anything.
enum Effect: ubyte{ reads, adds, changes }

struct Subroutine{
	string name;
	long[] sizes; // of its parameters
	Effect[] effects;
	int fresh=-1; // the parameter `f`, for results, and `t`, for what is |0⟩ again in the end; both are |0⟩ before a call
	int temporary=-1;
	int inverse=-1; // the one that undoes it
	int table=-1; // all that it does is to add an item of a table to one parameter
	bool controlled; // it does nothing where its first parameter, one qubit, is |0⟩
	bool calls; // whether it calls others
	size_t code; // where it starts

	/// Where the item of a table goes.
	int target()const{ return cast(int)sizes.length-1-(temporary>=0); }
}

/// The bits of a constant table, 64 to a word, with one word more.
struct Table{ ulong[] bits; long length; }

struct Program{
	Subroutine[] subroutines; // the last one is the program itself
	Table[] tables;
	uint[] code;
	long qubits;
	long free; // how many more compiled code takes at most
	long pairs; // so many statements are undone by others
	bool isPlain; // everything is done as it is in the circuit

	int main()const{ return cast(int)subroutines.length-1; }

	// -- code ------------------------------------------------------------------------------
	//
	// A statement is a word with what it is, its controls and which of them are to be 1, and how many words it has, and then its places.

	void add(const Statement[] body){
		void put(const Place q){
			const isLarge=q.at>>26||q.len>>32;
			enforce(q.at>=0,"a qubit before the first one");
			code~=cast(uint)(q.reg|(q.step!=0)<<3|(q.len==1)<<4|isLarge<<5|(q.at&0x3ffffff)<<6);
			if(isLarge) code~=[cast(uint)(q.at>>26),cast(uint)(q.len>>32)];
			if(q.len!=1) code~=cast(uint)q.len;
			if(q.step) code~=cast(uint)q.step;
		}
		void putAll(const Place[] places){
			code~=cast(uint)places.length;
			foreach(q;places) put(q);
		}
		size_t undo;
		foreach(ref s;body){
			const start=code.length;
			enforce(s.controls<8,"more than seven controls");
			code~=s.what|s.controls<<4|s.flag<<7|s.ones<<8;
			final switch(s.what){
				case What.flip, What.swap: foreach(q;s.places) put(q); break;
				case What.clear, What.ret: putAll(s.places); break;
				case What.call:
					code~=[cast(uint)s.callee,0];
					foreach(k;0..s.counts.length) putAll(s.argument(k));
					code[start+2]=cast(uint)(code.length-start);
					continue;
				case What.loop:
					enforce(s.rounds==cast(int)s.rounds,"too many rounds");
					code~=cast(uint)s.rounds;
					break;
				case What.end: break;
				case What.before: code~=cast(uint)s.rounds; putAll(s.places); break;
				// How many words it is to what comes after the statements in between.
				case What.undo: undo=start; code~=[cast(uint)s.rounds,0]; putAll(s.places); break;
				case What.undone: code~=cast(uint)s.rounds; code[undo+2]=cast(uint)(code.length-undo); break;
			}
			enforce(code.length-start<1<<16,"a statement that is too long");
			code[start]|=cast(uint)(code.length-start)<<16;
		}
	}

	/// The statements of a subroutine that is no look into a table.
	Statement[] statements(size_t number)const{
		auto to=appender!(Statement[]);
		const(uint)* p=code.ptr+subroutines[number].code;
		Place[] all(){
			auto places=new Place[*p++];
			foreach(ref q;places) q=placeAt(p);
			return places;
		}
		while(true){
			const at=p-code.ptr, w=*p++;
			Statement s={what: cast(What)(w&15),controls: w>>4&7,ones: w>>8&127,flag: (w&128)!=0,at: at};
			final switch(s.what){
				case What.flip, What.swap: foreach(k;0..s.controls+(s.what==What.flip?1:2)) s.places~=placeAt(p); break;
				case What.clear, What.ret: s.places=all(); break;
				case What.call:
					s.callee=*p;
					p+=2;
					foreach(k;0..subroutines[s.callee].sizes.length){
						auto given=all();
						s.counts~=cast(uint)given.length;
						s.places~=given;
					}
					break;
				case What.loop, What.undone: s.rounds=*p++; break;
				case What.end: break;
				case What.before: s.rounds=*p++; s.places=all(); break;
				case What.undo: s.rounds=*p; p+=2; s.places=all(); break;
			}
			to~=s;
			if(s.what==What.ret) return to[];
		}
	}

	// -- files -----------------------------------------------------------------------------

	private enum kind=0x3830_7469_7563_7269; // another one for another layout

	void save(string file)const{
		auto f=File(file,"wb");
		void put(T)(const T[] list){
			const long[1] n=list.length;
			f.rawWrite(n[]);
			if(list.length) f.rawWrite(list);
		}
		put([kind,qubits,free,pairs,isPlain,subroutines.length,tables.length]);
		foreach(ref s;subroutines){
			put(s.name);
			put(s.sizes);
			put(s.effects);
			put([s.fresh,s.temporary,s.inverse,s.table,s.controlled,s.calls]);
			put([s.code]);
		}
		foreach(ref t;tables){ put(t.bits); put([t.length]); }
		put(code);
	}

	static Program load(string file){
		auto f=File(file,"rb");
		T[] take(T)(){
			long[1] n;
			f.rawRead(n[]);
			auto list=new T[n[0]];
			if(list.length) f.rawRead(list);
			return list;
		}
		const head=take!long();
		enforce(head.length==7&&head[0]==kind,file~" is from another version");
		Program p={qubits: head[1],free: head[2],pairs: head[3],isPlain: head[4]!=0};
		p.subroutines=new Subroutine[head[5]];
		foreach(ref s;p.subroutines){
			s.name=cast(string)take!char();
			s.sizes=take!long();
			s.effects=take!Effect();
			const n=take!int();
			s.fresh=n[0]; s.temporary=n[1]; s.inverse=n[2]; s.table=n[3]; s.controlled=n[4]!=0; s.calls=n[5]!=0;
			s.code=take!size_t()[0];
		}
		p.tables=new Table[head[6]];
		foreach(ref t;p.tables){ t.bits=take!ulong(); t.length=take!long()[0]; }
		p.code=take!uint();
		return p;
	}
}

/// The place that is at `p` in the code, which goes on to the next one.
Place placeAt(ref const(uint)* p){
	const w=*p++;
	Place q={w>>6,1,0,w&7};
	if(w&32){ q.at|=cast(long)*p++<<26; const long more=*p++; if(!(w&16)) q.len=more<<32|*p++; }
	else if(!(w&16)) q.len=*p++;
	if(w&8) q.step=cast(int)*p++;
	return q;
}

// SPDX-License-Identifier: GPL-2.0-or-later
//
// Runs a program on one basis state. Subroutines that are compiled (compiler.d) run as such, and the others statement by statement, which is
// some forty times slower. What those do is counted, to know what is worth to be compiled, and how.
module circuit.interpreter;

import circuit.program;
import circuit.qubits;
import core.sys.posix.dlfcn: dlerror, dlopen, dlsym, RTLD_NOW;
import core.sys.posix.sys.mman;
import std.algorithm: max, min;
import std.array: appender;
import std.conv: text;
import std.exception: enforce;
import std.stdio: File;
import std.string: fromStringz, toStringz;

/// What has been counted in some runs of a program.
struct Counts{
	ulong[] times, steps; // how often each subroutine has run, and how many statements that was without those of what it calls
	uint[] hits; // how often each statement has done something, by where it is in the code of the program
	bool[] isKept; // for each pair (undone.d) whether what the first one changes is to be kept

	this(const ref Program p){
		times=new ulong[p.subroutines.length];
		steps=new ulong[p.subroutines.length];
		hits=new uint[p.code.length];
		isKept=new bool[p.pairs];
	}
	/// How many steps these are for.
	ulong runs()const{ return times[$-1]; }
	/// Add what has been counted in other steps. If these have been run with what is compiled for the steps so far, only `isRest` has been counted
	/// there, and all else has been as often as before. What there is for more than a thousand steps is made smaller again.
	void add(const Counts other,bool isRest=false){
		enum most=1000;
		const all=runs+other.runs, less=all>most?double(most)/all:1, more=isRest?less*all/max(runs,1):less;
		void sum(T)(T[] to,const T[] from){ foreach(k,ref x;to) if(x||from[k]) x=cast(T)max(x*more+from[k]*less+0.5,1); }
		sum(times,other.times);
		sum(steps,other.steps);
		sum(hits,other.hits);
		times[$-1]=min(all,most);
		foreach(k,x;other.isKept) if(x) isKept[k]=true;
	}
	/// Most of the numbers are 0, and only the others are in the file, each after its place.
	void save(string file)const{
		auto f=File(file,"wb");
		void put(T)(const T[] list){
			auto found=appender!(ulong[]);
			foreach(k,x;list) if(x) found~=[k,x];
			const size_t[2] n=[list.length,found[].length];
			f.rawWrite(n[]);
			if(n[1]) f.rawWrite(found[]);
		}
		put(times); put(steps); put(hits); put(isKept);
	}
	static Counts load(string file){
		auto f=File(file,"rb");
		void take(T)(ref T[] list){
			size_t[2] n;
			f.rawRead(n[]);
			list=new T[n[0]];
			auto found=new ulong[n[1]];
			if(n[1]) f.rawRead(found);
			for(size_t k=0;k<n[1];k+=2) list[found[k]]=cast(T)found[k+1];
		}
		Counts to;
		take(to.times); take(to.steps); take(to.hits); take(to.isKept);
		return to;
	}
}

final class Interpreter{
	Program program;
	Counts counts;
	long interpreted; // statements so far
	int tries=1; // how many calls with a |0⟩ as control to do for each subroutine, if the program is plain, to see that nothing changes

	/// A compiled subroutine, which is given all its parameters. It is false if it cannot do with them as they are.
	private alias Entry=extern(C) bool function(const(const(Ref)*)* given) nothrow @nogc;
	private alias SetUp=extern(C) void function(const(Given)* given) nothrow @nogc;
	int least=32; // how many statements undoing something has to take at least for that what was there is kept and put back instead
	private Entry[] entries;
	private static struct Pair{ ulong times, steps, words, start; bool isKept; Saved saved; }
	private Pair[] pairs;
	private int[] tried;
	private const(ulong)*[] tables;
	private static __gshared Interpreter it; // there is only one place for the qubits

	private enum pieces=1UL<<23; // room for so many pieces of lists

	this(Program program){
		enforce(!it,"there is a program already");
		this.program=program;
		counts=Counts(program);
		entries=new Entry[program.subroutines.length];
		pairs=new Pair[program.pairs];
		tried=new int[program.subroutines.length];
		const qubits=one+64+program.free, size=qubits/8+8;
		room(bits,size);
		version(linux) if(size<1L<<31){
			// There is less to look up if memory comes in large pages, but all of the qubits are in memory then.
			import core.sys.linux.sys.mman: madvise, MADV_HUGEPAGE;
			madvise(bits,size,MADV_HUGEPAGE);
		}
		room(touched,(qubits>>page)+2);
		top=cast(ubyte*)room(null,2*pieces*Piece.sizeof); // the second half is for compiled code
		turnBit(one,1);
		it=this;
	}
	private long one()const{ return (program.qubits+127)/64*64; }

	private static void* room(void* at,size_t size){
		auto p=mmap(at,size,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON,-1,0);
		enforce(p!=MAP_FAILED&&(!at||p==at),"not enough memory for the qubits");
		return p;
	}

	/// Take what is compiled from a library, and say how much that is.
	size_t use(string file){
		auto lib=dlopen(file.toStringz,RTLD_NOW);
		enforce(lib,dlerror().fromStringz.idup);
		foreach(ref t;program.tables) tables~=t.bits.ptr;
		const given=Given(&enterIt,tables.ptr,top+pieces*Piece.sizeof,one,one+64);
		auto setUp=cast(SetUp)dlsym(lib,"setUp");
		enforce(setUp,file~" is no compiled program");
		setUp(&given);
		size_t n=0;
		foreach(k,ref e;entries){ e=cast(Entry)dlsym(lib,text("e",k,'\0').ptr); n+=e!is null; }
		return n;
	}
	private static extern(C) void enterIt(int number,const(const(Ref)*)* given) nothrow @nogc{
		(cast(void delegate(int,const(const(Ref)*)*) nothrow @nogc)&it.enterOrStop)(number,given);
	}
	private void enterOrStop(int number,const(const(Ref)*)* given) nothrow{
		// Nothing can go through compiled code.
		try enter(number,given);
		catch(Exception e){
			import core.stdc.stdlib: exit;
			import core.stdc.stdio: fprintf, stderr;
			fprintf(stderr,"%.*s\n",cast(int)e.msg.length,e.msg.ptr);
			exit(1);
		}
	}

	/// Run the program once, on the qubits as they are.
	void run(){
		const Ref all;
		const(Ref)*[1] given=[&all];
		run(program.main,given.ptr);
		foreach(k,ref x;pairs) counts.isKept[k]=x.isKept;
	}

	private void enter(int number,const(const(Ref)*)* given){
		if(auto e=entries[number]) if(e(given)) return;
		run(number,given);
	}

	private void run(int number,const(const(Ref)*)* f){
		const code=program.code.ptr;
		const(uint)* p=code+program.subroutines[number].code, first;
		long i=0, rounds=0;
		ulong done=0;
		Place next(){ auto q=placeAt(p); q.at+=q.step*i; return q; }
		while(true){
			const start=p;
			const w=*p++;
			final switch(cast(What)(w&15)){
				case What.ret:
					foreach(_;0..*p++){
						const q=next();
						enforce(isZero(f[q.reg],q.at,q.len),text("qubits that are not |0⟩ in ",program.subroutines[number].name));
					}
					counts.times[number]++;
					counts.steps[number]+=done;
					interpreted+=done;
					return;
				case What.loop: rounds=*p++; first=p; break;
				case What.end: if(++i<rounds) p=first; else i=0; break;
				case What.flip, What.swap:
					done++;
					Wide[8] wide=void;
					int n=0;
					bool on=true;
					foreach(k;0..w>>4&7){
						const q=next();
						const one=(w>>8+k&1)!=0;
						if(q.len>1) wide[n++]=Wide(f[q.reg],q.at,one);
						else if(get(f[q.reg],q.at,1)!=one){ on=false; break; }
					}
					if(!on){ p=start+(w>>16); break; }
					counts.hits[start-code]++;
					const a=next();
					if((w&15)==What.swap){ const b=next(); swapWide(f[a.reg],a.at,f[b.reg],b.at,a.len,wide.ptr,n); }
					else if(a.len==1) flip(f[a.reg],a.at,1,1);
					else flipWide(f[a.reg],a.at,a.len,wide.ptr,n);
					break;
				case What.clear:
					done++;
					foreach(_;0..*p++){ const q=next(); clear(f[q.reg],q.at,q.len); }
					break;
				case What.call:
					if(call(f,p,i,(w&128)!=0)) counts.hits[start-code]++;
					p=start+start[2];
					break;
				case What.before:
					auto x=&pairs[*p++];
					x.saved.length=0;
					x.words=0;
					foreach(_;0..*p++){
						const q=next();
						if(x.isKept) x.saved.keep(f[q.reg],q.at,q.len); else x.words+=wordsIn(f[q.reg],q.at,q.len);
					}
					break;
				case What.undo:
					auto x=&pairs[*p++];
					const end=start+*p++;
					x.start=interpreted+done;
					x.saved.length=0;
					if(!x.isKept) foreach(_;0..*p++) next();
					else{
						foreach(_;0..*p++){ const q=next(); x.saved.putBack(f[q.reg],q.at,q.len); }
						p=end;
					}
					break;
				case What.undone:
					// Rather keep it next time, if that is less to do than to undo it.
					auto x=&pairs[*p++];
					x.times++;
					x.steps+=interpreted+done-x.start;
					x.isKept=x.steps>x.times*(least+least*x.words/64);
					break;
			}
		}
	}

	/// Do a call, whose words after the first one start at `p`, and say whether there was something to do.
	private bool call(const(const(Ref)*)* f,const(uint)* p,long i,bool isChecked){
		const number=*p;
		p+=2;
		const c=&program.subroutines[number];
		Ref[7] given=void;
		const(Ref)*[7] to=void;
		auto mine=top;
		scope(success) top=mine;
		bool on=true;
		foreach(k;0..c.sizes.length){
			auto r=&given[k];
			to[k]=r;
			const n=*p++;
			if(n==1){ const q=placeAt(p); *r=part(f[q.reg],q.at+q.step*i,q.len); }
			else{
				long length=0;
				begin(*r);
				foreach(_;0..n){ const q=placeAt(p); append(*r,length,f[q.reg],q.at+q.step*i,q.len); }
				finish(*r);
			}
			if(!k&&c.controlled&&!get(r,0,1)){
				on=false;
				if(!isChecked&&!(program.isPlain&&c.table<0&&tried[number]<tries)) return false;
			}
		}
		enforce(!isChecked||isZero(to[c.temporary],0,c.sizes[c.temporary]),text("qubits that are not |0⟩ before ",c.name));
		if(!on){
			if(program.isPlain&&c.table<0&&tried[number]<tries){
				tried[number]++;
				ulong[7] was;
				foreach(k,n;c.sizes) was[k]=signOf(to[k],0,n);
				enter(number,to.ptr);
				foreach(k,n;c.sizes) enforce(signOf(to[k],0,n)==was[k],c.name~" does something where its control is |0⟩");
			}
			return false;
		}
		enforce(c.fresh<0||isZero(to[c.fresh],0,c.sizes[c.fresh]),text("results that are not |0⟩ before ",c.name));
		if(c.table<0) enter(number,to.ptr);
		else{ look(*c,to.ptr); counts.times[number]++; }
		return true;
	}

	/// Add the item to the last qubits whose number is in the first ones after the control.
	private void look(const ref Subroutine c,const(const(Ref)*)* given){
		const t=&program.tables[c.table];
		const to=c.target, first=c.controlled?1:0;
		const row=to>first?get(given[first],0,cast(int)min(c.sizes[first],62)):0;
		const width=c.sizes[to];
		if((row+1)*width>t.length) return;
		for(long k=0;k<width;k+=64){
			const n=cast(int)min(64,width-k);
			flip(given[to],k,n,wordOf(t.bits.ptr,row*width+k,n));
		}
	}
}

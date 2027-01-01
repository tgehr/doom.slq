// SPDX-License-Identifier: GPL-2.0-or-later
//
// What a program does for nothing. A circuit keeps whatever it has computed on the way until it can be undone, and hands it from subroutine to
// subroutine for that. Where it is cleared instead (undone.d), nobody looks at most of it any more, so it need not be written, or even computed.
//
// From the program down to the last subroutine, it is found out what is |0⟩ for sure wherever a subroutine is called, and what somebody looks at
// afterwards. That goes for all calls that there are, also those that no step has come to so far.
module circuit.flow;

import circuit.interpreter: Counts;
import circuit.loops: endOf;
import circuit.program;
import std.algorithm: any, max, min;
import std.array: appender, replaceInPlace;

/// Some qubits of a register, as ranges that are sorted and apart from each other.
struct Ranges{
	static struct Range{ long at, end; }
	Range[] list;

	/// The first one that ends after `x`.
	private size_t after(long x)const{
		size_t a=0, b=list.length;
		while(a<b){ const m=(a+b)/2; if(list[m].end<=x) a=m+1; else b=m; }
		return a;
	}
	void add(long at,long end){
		if(at>=end) return;
		size_t a=after(at);
		if(a&&list[a-1].end==at) a--;
		size_t b=a;
		for(;b<list.length&&list[b].at<=end;b++){ at=min(at,list[b].at); end=max(end,list[b].end); }
		if(b==a+1) list[a]=Range(at,end); else list.replaceInPlace(a,b,[Range(at,end)]);
	}
	void remove(long at,long end){
		const a=after(at);
		size_t b=a;
		Range[] left;
		for(;b<list.length&&list[b].at<end;b++){
			if(list[b].at<at) left~=Range(list[b].at,at);
			if(list[b].end>end) left~=Range(end,list[b].end);
		}
		if(b>a) list.replaceInPlace(a,b,left);
	}
	bool overlaps(long at,long end)const{ const k=after(at); return k<list.length&&list[k].at<end; }
	/// What there is between `at` and `end`.
	Range[] within(long at,long end)const{
		Range[] to;
		for(size_t k=after(at);k<list.length&&list[k].at<end;k++) to~=Range(max(at,list[k].at),min(end,list[k].end));
		return to;
	}
}

/// Leaves out of a program what is of no use, and knows the rest.
struct Flow{
	Ranges[][] unknown; /// Of each parameter of each subroutine what may be something else than |0⟩ before a call.
	Ranges[][] needed; /// And what matters after one.
	private Program* program;
	private Counts* counts;

	/// With this, it is settled for all pairs whether something is undone or not. It is not if the counts say so, or if nobody has come there yet,
	/// and if it has all been done to qubits that were |0⟩, so that they can be cleared. The counts are for the new program afterwards.
	this(ref Program program,ref Counts counts){
		this.program=&program;
		this.counts=&counts;
		const n=program.subroutines.length;
		unknown=new Ranges[][n];
		needed=new Ranges[][n];
		foreach(k,ref f;program.subroutines){ unknown[k]=new Ranges[f.sizes.length]; needed[k]=new Ranges[f.sizes.length]; }
		foreach(r,size;program.subroutines[$-1].sizes){ unknown[$-1][r].add(0,size); needed[$-1][r].add(0,size); }
		auto isCalled=new bool[n];
		isCalled[$-1]=true;
		auto bodies=new Statement[][n];
		foreach_reverse(k,ref f;program.subroutines) if(isCalled[k]&&f.table<0){
			auto body=program.statements(k);
			if(!counts.times[k]) foreach(ref s;body) if(s.what==What.before) counts.isKept[s.rounds]=true;
			bodies[k]=forward(k,useful(k,forward(k,body,false)),true);
			foreach(ref s;bodies[k]) if(s.what==What.call) isCalled[s.callee]=true;
		}
		// Write it down again.
		const before=program.code;
		const hits=counts.hits;
		program.code=null;
		counts.hits=null;
		foreach(k,ref f;program.subroutines) if(f.table<0){
			Statement ret={what: What.ret};
			if(!bodies[k]) bodies[k]=[ret];
			f.effects=effectsOf(program,f.sizes.length,bodies[k]);
			f.code=program.code.length;
			program.add(bodies[k]);
			counts.hits.length=program.code.length;
			size_t i=0;
			foreach(ref s;program.statements(k)){ counts.hits[s.at]=hits[bodies[k][i].at]; i++; }
		}
	}

	private static Effect[] effectsOf(const ref Program program,size_t parameters,const Statement[] body){
		auto isRead=new bool[parameters], isChanged=new bool[parameters];
		foreach(ref s;body) final switch(s.what){
			case What.flip: foreach(q;s.places[0..$-1]) isRead[q.reg]=true; isChanged[s.places[$-1].reg]=true; break;
			case What.swap:
				foreach(q;s.places) isRead[q.reg]=true;
				foreach(q;s.places[$-2..$]) isChanged[q.reg]=true;
				break;
			case What.call:
				const c=&program.subroutines[s.callee];
				foreach(r,e;c.effects) if(r!=c.temporary) foreach(q;s.argument(r)){ isRead[q.reg]|=e!=Effect.adds; isChanged[q.reg]|=e!=Effect.reads; }
				break;
			case What.clear: foreach(q;s.places) isRead[q.reg]=isChanged[q.reg]=true; break;
			case What.ret, What.loop, What.end, What.before, What.undo, What.undone: break;
		}
		auto effects=new Effect[parameters];
		foreach(r,ref e;effects) e=!isChanged[r]?Effect.reads:isRead[r]?Effect.changes:Effect.adds;
		return effects;
	}

	/// Call `what` with each statement of a body, and with the round that it is in, in the order in which that happens or the other way round.
	private static void over(Statement[] body,bool isBack,scope void delegate(size_t k,long round) what){
		void loop(size_t first,size_t end,long rounds){
			const long size=end-first;
			foreach(j;0..rounds*size){ const x=isBack?rounds*size-1-j:j; what(first+x%size,x/size); }
		}
		if(!isBack) for(size_t k=0;k<body.length;k++){
			if(body[k].what!=What.loop){ what(k,0); continue; }
			const end=endOf(body,k);
			loop(k+1,end,body[k].rounds);
			k=end;
		}else for(size_t k=body.length;k-->0;){
			if(body[k].what!=What.end){ what(k,0); continue; }
			size_t first=k;
			while(body[first].what!=What.loop) first--;
			loop(first+1,k,body[first].rounds);
			k=first;
		}
	}
	private static Place placeIn(const Place q,long round){ return Place(q.at+q.step*round,q.len,0,q.reg); }

	/// From the first statement to the last one: what may be something else than |0⟩. This settles pairs, and leaves out what does nothing because
	/// something is |0⟩. In the end, `isLast`, it notes what the calls get.
	///
	/// Results are |0⟩ before a call that does something. If only other calls have results in the same place, they do nothing when this one does.
	/// Otherwise something is undone there, and that matters.
	private Statement[] forward(size_t number,Statement[] body,bool isLast){
		const f=&program.subroutines[number];
		auto full=new Ranges[f.sizes.length], others=new Ranges[f.sizes.length]; // the latter without the results of calls
		foreach(r;0..f.sizes.length) if(r!=f.temporary) foreach(x;[&full[r],&others[r]]) x.list=unknown[number][r].list.dup;
		auto isUsed=new bool[body.length]; // in some round
		size_t skip=0; // up to where nothing is done, because what would be undone is cleared
		auto instead=new Statement[][body.length];
		over(body,false,(k,round){
			auto s=&body[k];
			if(k<skip) return;
			bool isZero(const Place q){ const x=placeIn(q,round); return !full[x.reg].overlaps(x.at,x.at+x.len); }
			void write(const Place q,bool isResult=false){
				const x=placeIn(q,round);
				full[x.reg].add(x.at,x.at+x.len);
				if(!isResult) others[x.reg].add(x.at,x.at+x.len);
			}
			void empty(const Place q){ full[q.reg].remove(q.at,q.at+q.len); others[q.reg].remove(q.at,q.at+q.len); }
			final switch(s.what){
				case What.flip, What.swap:
					foreach(j,q;s.places[0..s.controls]) if((s.ones>>j&1)&&isZero(q)) return;
					if(s.what==What.swap&&isZero(s.places[$-1])&&isZero(s.places[$-2])) return;
					foreach(q;s.places[s.controls..$]) write(q);
					break;
				case What.call:
					const c=&program.subroutines[s.callee];
					if(c.controlled&&isZero(s.argument(0)[0])) return;
					if(isLast&&c.table<0) foreach(r;0..c.sizes.length) if(r!=c.temporary&&r!=c.fresh){
						long done=0;
						foreach(q;s.argument(r)){
							const x=placeIn(q,round);
							foreach(y;full[x.reg].within(x.at,x.at+x.len)) unknown[s.callee][r].add(done+y.at-x.at,done+y.end-x.at);
							done+=q.len;
						}
					}
					if(c.fresh>=0) foreach(q;s.argument(c.fresh)){ const x=placeIn(q,round); s.isAfterOthers|=others[x.reg].overlaps(x.at,x.at+x.len); }
					foreach(r,e;c.effects) if(r!=c.temporary&&e!=Effect.reads) foreach(q;s.argument(r)) write(q,r==c.fresh);
					break;
				case What.clear:
					Statement left={what: What.clear,at: s.at};
					foreach(q;s.places){
						foreach(x;full[q.reg].within(q.at,q.at+q.len)) left.places~=Place(x.at,x.end-x.at,0,q.reg);
						empty(q);
					}
					if(!left.places.length) return;
					instead[k]=[left];
					break;
				case What.before:
					if(s.places.any!(q=>!isZero(q))) counts.isKept[s.rounds]=false;
					return;
				case What.undo:
					if(!counts.isKept[s.rounds]) return;
					skip=k;
					while(body[skip].what!=What.undone) skip++;
					Statement clear={what: What.clear,places: s.places,at: s.at};
					foreach(q;s.places) empty(q);
					instead[k]=[clear];
					break;
				case What.undone: return;
				case What.ret:
					if(f.temporary<0) break;
					auto rest=full[f.temporary];
					foreach(q;s.places) rest.remove(q.at,q.at+q.len);
					Statement clear={what: What.clear,at: s.at};
					foreach(x;rest.list) clear.places~=Place(x.at,x.end-x.at,0,f.temporary);
					if(clear.places.length) instead[k]=[clear,*s];
					break;
				case What.loop, What.end: assert(0);
			}
			isUsed[k]=true;
		});
		auto to=appender!(Statement[]);
		foreach(k,ref s;body){
			if(s.what==What.end&&to[][$-1].what==What.loop) to.shrinkTo(to[].length-1);
			else if(s.what==What.loop||s.what==What.end) to~=s;
			else if(isUsed[k]){ if(instead[k].length) to~=instead[k]; else to~=s; }
		}
		return to[];
	}

	/// From the last statement to the first one: what matters. Statements are left out that change nothing that does.
	private Statement[] useful(size_t number,Statement[] body){
		const f=&program.subroutines[number];
		auto isUsed=new bool[body.length], isSkipped=new bool[body.length]; // in some round
		// If a loop does something for one round, all rounds do it, and for that they need what it looks at. This may be known only at the end.
		for(bool isDone=false;!isDone;){
			isDone=true;
			lookBack(number,body,isUsed,isSkipped);
			foreach(k,ref x;isSkipped){ if(x&&isUsed[k]) isDone=false; x=false; }
		}
		auto to=appender!(Statement[]);
		foreach(k,ref s;body){
			if(s.what==What.end){ if(to[][$-1].what==What.loop) to.shrinkTo(to[].length-1); else to~=s; }
			else if(s.what==What.loop||isUsed[k]) to~=s;
		}
		return to[];
	}
	/// Go through a body once for that. What is used already counts as such, and what is not in some round is skipped.
	private void lookBack(size_t number,Statement[] body,bool[] isUsed,bool[] isSkipped){
		const f=&program.subroutines[number];
		auto live=new Ranges[f.sizes.length];
		foreach(r,ref x;live) if(r!=f.temporary) x.list=needed[number][r].list.dup;
		// `t` is cleared in the end, whatever is in it.
		over(body,true,(k,round){
			auto s=&body[k];
			bool isLive(const Place q){ const x=placeIn(q,round); return live[x.reg].overlaps(x.at,x.at+x.len); }
			void look(const Place q){ const x=placeIn(q,round); live[x.reg].add(x.at,x.at+x.len); }
			bool isOf(const Place[] changed){ if(isUsed[k]||changed.any!isLive) return true; isSkipped[k]=true; return false; }
			final switch(s.what){
				case What.flip: if(!isOf(s.places[$-1..$])) return; foreach(q;s.places[0..$-1]) look(q); break;
				case What.swap: if(!isOf(s.places[$-2..$])) return; foreach(q;s.places) look(q); break;
				case What.clear: foreach(q;s.places) live[q.reg].remove(q.at,q.at+q.len); break;
				case What.ret: foreach(q;s.places) look(q); break;
				case What.call:
					const c=&program.subroutines[s.callee];
					const(Place)[] changed;
					foreach(r,e;c.effects) if(r!=c.temporary&&e!=Effect.reads){
						long done=0;
						foreach(q;s.argument(r)){
							const x=placeIn(q,round);
							if(c.table<0) foreach(y;live[x.reg].within(x.at,x.at+x.len)) needed[s.callee][r].add(done+y.at-x.at,done+y.end-x.at);
							done+=q.len;
						}
						changed~=s.argument(r);
					}
					if(!isOf(changed)) return;
					foreach(r,e;c.effects) if(r==c.temporary?s.flag:r==c.fresh?s.isAfterOthers:e!=Effect.adds) foreach(q;s.argument(r)) look(q);
					break;
				case What.before, What.undo, What.undone, What.loop, What.end: assert(0);
			}
			isUsed[k]=true;
		});
	}
}

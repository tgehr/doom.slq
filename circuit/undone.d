// SPDX-License-Identifier: GPL-2.0-or-later
//
// What is undone in a subroutine, and need not be done for that.
//
// A circuit has to undo whatever it has computed on the way. Here it is known what there was before: if something is undone that has been done
// to qubits that were |0⟩, they can be cleared, and what is only done to qubits that are cleared before anything looks at them is of no use.
// Where a call, or a loop, is undone that has changed something else, its places are noted, so that what was there can be kept and put back.
module circuit.undone;

import circuit.program;
import std.algorithm: all, any, countUntil, filter, max, min, remove, SwapStrategy;
import std.array: appender, array;

struct Body{
	private Program* program;
	private Subroutine* f;
	private Open open;
	private Copies copies;
	private Part[] list;
	private static struct Pair{ size_t first, second; Place[] changed, back; }
	private Pair[] pairs;

	this(Program* program,Subroutine* f){
		this.program=program;
		this.f=f;
		f.effects=new Effect[f.sizes.length];
	}

	/// What there is to do instead of these statements, or the same if it is to be plain. This also finds out what the subroutine does with its
	/// parameters, and whether `t` has to be looked at before a call, and in the end.
	Statement[] leaveOut(Statement[] statements,bool isPlain){
		f.calls=statements.any!(s=>s.what==What.call);
		auto isRead=new bool[f.sizes.length], isAdded=new bool[f.sizes.length];
		for(size_t k=0;k<statements.length;){
			auto end=k+1;
			if(statements[k].what==What.loop) end+=statements[k..$].countUntil!(s=>s.what==What.end);
			auto part=partOf(statements[k..end]);
			k=end;
			foreach(q;part.reads) isRead[q.reg]=true;
			foreach(q;part.adds) isAdded[q.reg]=true;
			foreach(q;part.changes) isRead[q.reg]=isAdded[q.reg]=true;
			add(part);
		}
		if(copies.needFresh) isRead[f.fresh]=true;
		foreach(k,ref effect;f.effects) effect=!isAdded[k]?Effect.reads:isRead[k]?Effect.changes:Effect.adds;
		// It does not matter what has been there before if something is only added to it.
		if(f.fresh>=0&&f.effects[f.fresh]!=Effect.changes) f.fresh=-1;
		Statement end={what: What.ret};
		if(f.temporary>=0){
			const t=Place(0,f.sizes[f.temporary],0,f.temporary);
			if(t.len>0&&(isPlain||!isZero(t))) end.places=[t];
		}
		return (isPlain?statements:left)~end;
	}

	/// Whether these qubits are |0⟩ for sure: nothing has been done to them that has not been undone.
	private bool isZero(const Place q){ return q.reg==f.temporary&&!open.isChanged(q); }

	private void add(Part part){
		const rounds=part.rounds;
		foreach(ref s;part.code) if(s.what==What.call){
			const own=program.subroutines[s.callee].temporary;
			if(own>=0) foreach(q;s.argument(own)){ const t=q.over(rounds); s.flag|=!isZero(t)||rounds>1&&part.doesSomethingTo(t); }
		}
		Pair pair={second: list.length};
		part.place=list.length;
		list~=part;
		if(!open.isUndoneBy(part,(a,b)=>isBackwards(a,b),pair.first)){
			if(rounds==1&&isLong(part)&&copies.undoes(*program,*f,open,part.code[0],pair.first,pair.changed,pair.back)){ pairs~=pair; return; }
			if(rounds==1) copies.note(*f,open,part.code[0]);
			open.add(part);
			return;
		}
		// What is |0⟩ now can be cleared.
		Place[] zeros;
		foreach(q;part.adds~part.changes) if(q.reg==f.temporary) foreach(z;open.unchanged(q)) join(zeros,z);
		if(isLong(part)){
			foreach(q;part.adds~part.changes){
				auto left=[q];
				foreach(z;zeros) left=without(left,z);
				pair.changed~=left;
			}
			pair.back=pair.changed;
			pairs~=pair;
		}
		if(!zeros.length) return;
		Statement clear={what: What.clear,places: zeros};
		Part x={code: [clear],changes: zeros};
		list~=x;
	}

	/// Whether it may be worth it to keep what something changes rather than to undo it: it calls something that calls something.
	private bool isLong(const Part part){ return part.code.any!(s=>s.what==What.call&&program.subroutines[s.callee].calls); }

	/// The statements that are of any use.
	private Statement[] left(){
		auto isUsed=new bool[list.length];
		bool isCleared(size_t k){ return k+1<list.length&&list[k+1].code[0].what==What.clear; }
		// From the end on, qubits that are cleared before anything looks at them.
		Place[] dead;
		foreach_reverse(k,ref part;list){
			if(part.code[0].what==What.clear){
				foreach(q;part.changes) join(dead,q);
				if(dead.length>200) dead=dead[100..$];
				continue;
			}
			bool isDead(const Place q){ return dead.any!(x=>x.reg==q.reg&&x.at<=q.at&&q.at+q.len<=x.at+x.len); }
			const changes=part.adds~part.changes;
			isUsed[k]=!(changes.length&&changes.all!isDead);
			if(isUsed[k]) foreach(q;part.reads~changes~part.scratch) if(dead.any!(x=>x.overlaps(q))) dead=without(dead,q);
			// What is undone is |0⟩ then, and has to be cleared only if that is left out.
			if(!isUsed[k]&&isCleared(k)) isUsed[k+1]=true;
		}
		Pair*[size_t] starts, ends;
		foreach(ref each;pairs) if(isUsed[each.first]&&isUsed[each.second]) starts[each.first]=ends[each.second]=&each;
		long number(Pair* pair){ return program.pairs+(pair-pairs.ptr); }
		auto to=appender!(Statement[]);
		foreach(k,ref part;list) if(isUsed[k]){
			if(auto pair=k in starts){
				Statement s={what: What.before,places: (*pair).changed,rounds: number(*pair)};
				to~=s;
			}
			if(auto pair=k in ends){
				Statement before={what: What.undo,places: (*pair).back,rounds: number(*pair)}, after={what: What.undone,rounds: number(*pair)};
				to~=before~part.code~after;
				if(isCleared(k)) to~=list[k+1].code; // `part` may be left out later on
				continue;
			}
			// Things of the same kind right after each other are one, if their qubits are.
			auto s=&part.code[0], last=to[].length?&to[][$-1]:null;
			if(last&&s.what==What.clear&&last.what==What.clear){ foreach(q;s.places) join(last.places,q); continue; }
			if(last&&s.what==What.flip&&last.what==What.flip&&!s.controls&&!last.controls){
				const a=last.places[0], b=s.places[0];
				if(a.reg==b.reg&&a.at+a.len==b.at){ last.places=[Place(a.at,a.len+b.len,0,a.reg)]; continue; }
			}
			to~=part.code;
		}
		program.pairs+=pairs.length;
		return to[];
	}

	/// What `code`, a statement or a loop, does with which qubits, `t` of a call aside.
	private Part partOf(Statement[] code){
		Part to={code: code};
		const rounds=to.rounds;
		foreach(ref s;code) final switch(s.what){
			case What.loop, What.end: break;
			case What.flip:
				foreach(q;s.places[0..$-1]) to.reads~=q.over(rounds);
				to.adds~=s.places[$-1].over(rounds);
				break;
			case What.swap:
				foreach(q;s.places[0..$-2]) to.reads~=q.over(rounds);
				foreach(q;s.places[$-2..$]) to.changes~=q.over(rounds);
				break;
			case What.call:
				const c=&program.subroutines[s.callee];
				foreach(k;0..c.sizes.length) foreach(q;s.argument(k)){
					if(k==c.temporary) to.scratch~=q.over(rounds);
					else if(c.effects[k]==Effect.reads) to.reads~=q.over(rounds);
					else if(c.effects[k]==Effect.adds) to.adds~=q.over(rounds);
					else to.changes~=q.over(rounds);
				}
				break;
			case What.clear, What.before, What.undo, What.undone, What.ret: assert(0);
		}
		// In a loop, what one round adds the next one may look at.
		if(code.length>1&&to.reads.any!(r=>to.adds.any!(a=>a.overlaps(r)))){ to.changes~=to.adds; to.adds=null; }
		to.sign=signOf(code,rounds);
		return to;
	}

	/// Whether `b` is `a` backwards, statement by statement. A loop can also go the same way if its rounds have nothing to do with each other.
	private bool isBackwards(const Statement[] a,const Statement[] b)const{
		if(a.length!=b.length) return false;
		const rounds=a[0].what==What.loop?a[0].rounds:1;
		const isSameWay=rounds>1&&a.length>2&&a[1].places.length&&b[$-2].places.length&&a[1].places[0]==b[$-2].places[0]&&isInAnyOrder(a);
		foreach(k,ref s;a){
			const t=&b[$-1-k];
			if(s.what==What.loop||s.what==What.end){
				if(t.what!=(s.what==What.loop?What.end:What.loop)||t.what==What.loop&&t.rounds!=rounds) return false;
				continue;
			}
			if(t.what!=s.what||t.controls!=s.controls||t.ones!=s.ones||t.counts!=s.counts||t.places.length!=s.places.length) return false;
			if(s.what==What.call&&t.callee!=program.subroutines[s.callee].inverse) return false;
			foreach(i,q;s.places){
				const r=t.places[i];
				if(isSameWay?r!=q:r.reg!=q.reg||r.len!=q.len||r.step!=-q.step||r.at!=q.at+q.step*(rounds-1)) return false;
			}
		}
		return true;
	}

	/// Whether each round of a loop changes something else, which no other round looks at.
	private bool isInAnyOrder(const Statement[] loop)const{
		const rounds=loop[0].rounds;
		foreach(ref s;loop[1..$-1]){
			if(s.what!=What.flip) return false;
			const to=s.places[$-1];
			if(to.step<to.len&&-to.step<to.len) return false;
			foreach(ref other;loop[1..$-1]) foreach(q;other.places) if(q!=to&&q.over(rounds).overlaps(to.over(rounds))) return false;
		}
		return true;
	}

	/// A number that is the same for what undoes this.
	private ulong signOf(const Statement[] code,long rounds)const{
		static ulong mix(ulong h,ulong x){ h=(h^x)*0x9e3779b97f4a7c15; return h^h>>29; }
		ulong sign=0;
		foreach(ref s;code) if(s.what!=What.loop&&s.what!=What.end){
			ulong h=s.what;
			if(s.what==What.call) h|=cast(ulong)max(s.callee,program.subroutines[s.callee].inverse)<<8;
			foreach(q;s.places){ const a=q.over(rounds); h=mix(mix(h,a.at<<3|a.reg),a.len); }
			sign+=mix(h,rounds);
		}
		return sign;
	}
}

private:

/// A statement or a loop, and what it does with which qubits.
struct Part{
	Statement[] code;
	Place[] reads, adds, changes;
	Place[] scratch; // `t` of calls, which is |0⟩ before and after
	ulong sign; // the same for what undoes it
	bool isFixed; // nothing can undo it any more
	size_t place; // where it is in the list

	long rounds()const{ return code[0].what==What.loop?code[0].rounds:1; }
	bool doesSomethingTo(const Place q)const{ return adds.any!(w=>w.overlaps(q))||changes.any!(w=>w.overlaps(q)); }
}

/// `ranges` without `q`.
Place[] without(const Place[] ranges,const Place q){
	Place[] left;
	foreach(x;ranges){
		if(!x.overlaps(q)){ left~=x; continue; }
		if(x.at<q.at) left~=Place(x.at,q.at-x.at,0,x.reg);
		if(x.at+x.len>q.at+q.len) left~=Place(q.at+q.len,x.at+x.len-q.at-q.len,0,x.reg);
	}
	return left;
}
/// Add `q` to the ranges `to`, as few as there are.
void join(ref Place[] to,const Place q){
	foreach(ref x;to) if(x.reg==q.reg&&x.at<=q.at+q.len&&q.at<=x.at+x.len){
		const end=max(x.at+x.len,q.at+q.len);
		x.at=min(x.at,q.at);
		x.len=end-x.at;
		return;
	}
	to~=q;
}

/// The parts of a body that have not been undone so far, to be found by the qubits that they work on, and by what they look like.
///
/// `x` undoes an earlier `a` that is the same backwards if what `a` worked on holds now what it held right after `a`. What has only looked at it
/// since then is not in the way, but if that had looked at something that `a` changed, then it cannot be undone itself any more by doing the same
/// again.
struct Open{
	Part[] parts; // the ones that are undone have no code any more
	private uint[][ulong] bySign;
	private Index looking, changing;

	void add(Part x){
		const k=cast(uint)parts.length;
		parts~=x;
		bySign.require(x.sign,null)~=k;
		looking.add(x.reads,k);
		changing.add(x.adds,k);
		changing.add(x.changes,k);
	}
	private void drop(uint k){
		if(!parts[k].isFixed) fix(k);
		looking.remove(parts[k].reads,k);
		changing.remove(parts[k].adds,k);
		changing.remove(parts[k].changes,k);
		parts[k]=Part.init;
	}
	/// Nothing can undo part `k` any more.
	void fix(uint k){
		if(parts[k].isFixed) return;
		.drop(bySign[parts[k].sign],k);
		parts[k].isFixed=true;
	}
	/// If `x` undoes one of them, forget that one, which was at `place` in the list.
	bool isUndoneBy(const Part x,scope bool delegate(const Statement[] a,const Statement[] b) isBackwards,out size_t place){
		const same=bySign.get(x.sign,null);
		if(!same.length||!isBackwards(parts[same[$-1]].code,x.code)) return false;
		const k=same[$-1];
		// What has been done since then to what it works on is in the way.
		foreach(q;x.reads~x.changes) if(isChanged(q,k)) return false;
		foreach(q;x.adds) if(changing.any(q,k,i=>parts[i].changes.any!(w=>w.overlaps(q)))) return false;
		foreach(q;x.adds~x.changes) looking.any(q,k,(i){
			if(parts[i].reads.any!(w=>w.overlaps(q))) fix(i);
			return false;
		});
		place=parts[k].place;
		drop(k);
		return true;
	}
	/// Nothing of what part `k` has done to `q` is left.
	void forget(uint k,const Place q){
		changing.remove(parts[k].adds,k);
		changing.remove(parts[k].changes,k);
		parts[k].adds=without(parts[k].adds,q);
		parts[k].changes=without(parts[k].changes,q);
		changing.add(parts[k].adds,k);
		changing.add(parts[k].changes,k);
		fix(k);
	}
	/// Whether those after part `k` and before part `end` change something of `q`.
	bool isChanged(const Place q,long k=-1,long end=long.max){ return changing.any(q,k,i=>i<end&&parts[i].doesSomethingTo(q)); }
	/// The parts of `q` that they have not changed.
	Place[] unchanged(const Place q){
		Place[] left=[q];
		changing.any(q,-1,(i){
			foreach(w;parts[i].adds~parts[i].changes) if(left.any!(x=>x.overlaps(w))) left=without(left,w);
			return !left.length;
		});
		return left;
	}
}

void drop(ref uint[] list,uint k){ list=list.remove!(x=>x==k,SwapStrategy.stable); }

/// Numbers by places. A place is found by its blocks, whose size depends on its own, so that they are not many.
struct Index{
	private uint[][ulong] byBlock; // in their order
	private int[8][levels] places; // how many places there are of each size in each register
	private enum levels=8, many=32;

	private static long sizeOf(int level){ return 128L<<5*level; }
	private static int levelOf(long len){ int l=0; while(len>sizeOf(l)*many&&l<levels-1) l++; return l; }
	private static ulong key(int level,long block,int reg){ return cast(ulong)level<<60|block<<3|reg; }

	void add(const Place[] list,uint k){
		foreach(q;list) if(q.len){
			const l=levelOf(q.len), size=sizeOf(l);
			places[l][q.reg]++;
			foreach(b;q.at/size..(q.at+q.len-1)/size+1){
				auto at=&byBlock.require(key(l,b,q.reg),null);
				size_t i=at.length;
				while(i&&(*at)[i-1]>k) i--;
				if(i&&(*at)[i-1]==k) continue;
				if(i==at.length) *at~=k; else *at=(*at)[0..i]~k~(*at)[i..$];
			}
		}
	}
	void remove(const Place[] list,uint k){
		foreach(q;list) if(q.len){
			const l=levelOf(q.len), size=sizeOf(l);
			places[l][q.reg]--;
			foreach(b;q.at/size..(q.at+q.len-1)/size+1) drop(byBlock[key(l,b,q.reg)],k);
		}
	}
	/// Ask `what` about the numbers after `k` whose places have something to do with `q`, from the last one on, and maybe others, some more than
	/// once, until it says yes.
	bool any(const Place q,long k,scope bool delegate(uint) what){
		if(!q.len) return false;
		foreach(l;0..levels) if(places[l][q.reg]){
			const size=sizeOf(l), first=q.at/size, last=(q.at+q.len-1)/size;
			if(last-first>byBlock.length){
				// Rather all blocks that there are.
				foreach(list;byBlock.byValue) foreach_reverse(i;list){ if(i<=k) break; if(what(i)) return true; }
				return false;
			}
			foreach(b;first..last+1) if(auto list=key(l,b,q.reg) in byBlock) foreach_reverse(i;*list){ if(i<=k) break; if(what(i)) return true; }
		}
		return false;
	}
}

/// What is a copy of something else in a body, and calls that may be undone with copies.
///
/// What a function gives back stays, and what else it has left is undone. For that, what stays is copied, and the function is undone on the copy.
/// So afterwards, the copy is what was there before the function.
struct Copies{
	private static struct Copy{ Place from, to; long part; }
	private Copy[] copies;
	private uint[][int] calls; // the open parts that are calls, by what they call
	bool needFresh; // whether this goes wrong if `f` is not |0⟩ before

	/// Before `s` is added to `open`: see whether it makes a copy, or may be undone later.
	void note(const ref Subroutine f,ref Open open,const ref Statement s){
		if(s.what==What.call){ calls.require(s.callee,null)~=cast(uint)open.parts.length; return; }
		if(s.what!=What.flip) return;
		const to=s.places[$-1];
		auto from=Place(0,0,0,-1);
		foreach(k,q;s.places[0..$-1]){
			if(f.controlled&&q.reg==0&&(s.ones>>k&1)) continue;
			if(from.reg>=0||q.len!=to.len||!(s.ones>>k&1)) return;
			from=q;
		}
		if(from.reg>=0&&to.len>1&&to.reg==f.temporary&&!open.isChanged(to)) copies~=Copy(from,to,open.parts.length);
	}

	/// Whether `s` undoes an open part, a call, if what was copied since then counts as what it is a copy of. That one was at `first` in the
	/// list. Then `changed` is what it has changed, and `back` is where that has to be put back. What is left of the two in `open` is what stays.
	bool undoes(
		const ref Program program,const ref Subroutine f,ref Open open,const ref Statement s,out size_t first,out Place[] changed,out Place[] back
	){
		const other=s.what==What.call?program.subroutines[s.callee].inverse:-1;
		auto list=other>=0?other in calls:null;
		if(!list) return false;
		const c=&program.subroutines[other];
		next: foreach_reverse(k;*list){
			if(!open.parts[k].code.length) continue;
			const p=&open.parts[k].code[0];
			changed=back=null;
			long[] by; // the parts that have made the copies, or -1
			foreach(i;0..c.sizes.length) if(i!=c.temporary){
				auto a=p.argument(i).dup, b=s.argument(i).dup;
				while(a.length){
					const n=min(a[0].len,b[0].len), x=Place(a[0].at,n,0,a[0].reg), y=Place(b[0].at,n,0,b[0].reg);
					long copy=-1;
					if(!isSame(open,x,y,k,copy)) continue next;
					if(c.effects[i]!=Effect.reads){ changed~=x; back~=y; by~=copy; }
					foreach(l;[&a,&b]) if((*l)[0].len==n) *l=(*l)[1..$]; else{ (*l)[0].at+=n; (*l)[0].len-=n; }
				}
			}
			first=open.parts[k].place;
			drop(*list,k);
			foreach(i,x;changed){
				if(x==back[i]){ open.forget(k,x); continue; }
				// What stays was |0⟩ before, if that is where results go, or `t`. Then the copy is so now.
				if(open.isChanged(x,-1,k)||x.reg!=f.fresh&&x.reg!=f.temporary){ open.fix(cast(uint)by[i]); continue; }
				if(x.reg==f.fresh) needFresh=true;
				open.forget(cast(uint)by[i],back[i]);
			}
			return true;
		}
		return false;
	}

	/// Whether `y` holds now what `x` has held right after open part `k`, and the open part that has made the copy, if it is one.
	private bool isSame(ref Open open,const Place x,const Place y,long k,ref long copy){
		if(x==y) return !open.isChanged(x,k);
		foreach_reverse(c;copies) if(c.part>k&&c.to.reg==y.reg&&c.from.reg==x.reg&&y.at>=c.to.at&&y.at-c.to.at==x.at-c.from.at&&y.at+y.len<=c.to.at+c.to.len){
			copy=c.part;
			return open.parts[c.part].code.length&&!open.isChanged(x,k,c.part)&&!open.isChanged(y,c.part);
		}
		return false;
	}
}

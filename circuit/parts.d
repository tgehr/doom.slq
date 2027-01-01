// SPDX-License-Identifier: GPL-2.0-or-later
//
// How compiled subroutines have the qubits of their parameters. This is what makes them fast.
//
// A parameter is cut into parts by what the subroutine and those that it calls do with it. A part on which they work again and again is in
// variables, 64 qubits in each, so that gates on ranges of it are instructions on registers. Of other parts only the place is given: the number of
// the first qubit if they are in one piece whoever calls, and otherwise a list of pieces. What is used of `t` is in variables that are made for it
// where that is possible, and then nothing is left of most of what only puts `t` back to |0⟩: nobody looks at these variables any more.
module circuit.parts;

import circuit.flow: Flow;
import circuit.interpreter: Counts;
import circuit.looks: Look, looksOf;
import circuit.loops;
import circuit.program;
import circuit.qubits: page;
import std.algorithm: all, any, canFind, count, filter, map, max, maxElement, min, minElement, sort, sum, uniq;
import std.array: array, join;
import std.range: assumeSorted, iota;

/// A part of a parameter.
struct Part{
	int reg;
	long at, len;
	bool isOwn; // made for it in each call: of `t`, or because it is |0⟩ before each call and of no use after any
	bool isValue; // in variables
	bool isWhole=true; // otherwise: whether it is in one piece in all calls
	bool isRead, isWritten;
	bool isFresh, isWanted=true; // whether it is |0⟩ before each call, and whether somebody looks at it after one
	long home; // where it begins in the frame, if it is its own, and not in variables
	int slot=-1; // where the number of its first qubit is in the table of those, if there are many

	bool isWord()const{ return isValue&&len<=64; }
	bool isIn()const{ return isRead&&!isFresh; } // what a call has to put into the variables
	bool isOut()const{ return isWritten&&isWanted; } // and to take from them
	long end()const{ return at+len; }
	/// Let it go on up to the end of one that comes after it.
	private void extend(const Part next){
		len=next.end-at;
		isRead|=next.isRead;
		isWritten|=next.isWritten;
		isFresh&=next.isFresh;
		isWanted|=next.isWanted;
	}
}

struct Shape{
	bool isCompiled; // otherwise it is interpreted, and its parameters are parts, or are cut where others have pieces
	bool isLook; // or there is code that does what it comes to wherever it is called (looks.d)
	bool needsFrame; // it has to know where there are qubits for it, or for what it calls
	long frame; // how many it needs for itself
	Part[] parts; // of the parameters in their order, those of `t`, too
	int slots; // for how many parts there is a table of first qubits
}

final class Layout{
	Program program;
	Shape[] shapes;
	Statement[][] bodies; // of those that are called, and do not only look for something
	Look[] looks;
	bool[] isCalled;
	long free; // how many qubits all frames take that there can be at the same time, and what is called that is not compiled
	private const Counts counts;
	private const Flow flow;
	private bool[][] isFetched; // for each parameter whether parts with few qubits are in variables in any case

	private enum longest=512, longestOwn=4096; // qubits of a part in variables, and of one of its own
	private enum mostOwn=1024; // words of its own, all in all
	private enum few=128;
	private static long words(long n){ return (n+63)/64; }

	/// For a program that goes on to do what it has done when these were counted. What has run then is compiled, but not if it has more than `most`
	/// statements for each time that it has run.
	this(Program program,const Counts counts,const Flow flow,ulong most){
		this.program=program;
		this.counts=counts;
		this.flow=flow;
		const n=program.subroutines.length;
		bodies=new Statement[][n];
		isFetched=new bool[][n];
		looks=looksOf(program);
		isCalled=new bool[n];
		isCalled[program.main]=true;
		foreach_reverse(k,ref f;program.subroutines) if(isCalled[k]&&!looks[k].isFound){
			auto body=program.statements(k);
			foreach(ref s;body) if(s.what==What.call&&counts.hits[s.at]) isCalled[s.callee]=true;
			isFetched[k]=new bool[f.sizes.length];
			bodies[k]=expanded(body);
		}
		foreach(_;0..4){
			shapes=new Shape[n];
			foreach(k,ref s;shapes) s.isLook=looks[k].isFound;
			foreach(k,ref f;program.subroutines) if(bodies[k]){
				auto s=&shapes[k];
				s.isCompiled=counts.times[k]*most>=bodies[k].length&&k!=program.main;
				if(!s.isCompiled){ foreach(i,size;f.sizes) s.parts~=Part(cast(int)i,0,size,i==f.temporary); continue; }
				s.parts=partsOf(k);
				foreach(ref p;s.parts) if(p.isOwn&&!p.isValue){
					// What is on a page of its own is easier to clear.
					const unit=p.len<1L<<page?64:1L<<page;
					p.home=(s.frame+unit-1)/unit*unit;
					s.frame=p.home+(p.len+63)/64*64;
				}
				bool isFrame(const ref Shape other){ return !other.isLook&&(!other.isCompiled||other.needsFrame); }
				s.needsFrame=s.frame||bodies[k].any!((ref x)=>x.what==What.call&&isFrame(shapes[x.callee]));
			}
			findPieces();
			// To fetch a few qubits is cheaper than to say where their pieces are, even if they are not needed each time.
			bool isDone=true;
			foreach(k,ref s;shapes) foreach(ref p;s.parts) if(!p.isValue&&!p.isWhole&&p.len<=few&&!isFetched[k][p.reg]){
				isFetched[k][p.reg]=true;
				isDone=false;
			}
			if(isDone) break;
		}
		auto taken=new long[n];
		foreach(k,ref s;shapes) if(bodies[k]){
			foreach(ref x;bodies[k]) if(x.what==What.call&&!looks[x.callee].isFound){
				long more=taken[x.callee];
				// What is in variables, and `t`, is put among the qubits for one that is not compiled, each part in words of its own.
				if(s.isCompiled&&!shapes[x.callee].isCompiled) more+=program.subroutines[x.callee].sizes.sum+64*(x.places.length+s.parts.length);
				taken[k]=max(taken[k],more);
			}
			taken[k]+=s.frame;
		}
		free=taken[program.main];
	}

	// -- uses ------------------------------------------------------------------------------

	/// What is done with some qubits: a gate, they are given to a subroutine that has them in variables, or to one that has to know where they are, or
	/// something that does not care.
	private enum Use: ubyte{ gate, value, place, any }
	private static struct Used{ Place q; Use use; bool reads, writes; double times; }

	/// All that subroutine `number` does with its registers, and how often in all its calls together. What calls do with their `t` is left out.
	private Used[] usesOf(size_t number){
		Used[] to;
		const f=&program.subroutines[number];
		long rounds=1;
		foreach(ref s;bodies[number]){
			double times=counts.hits[s.at];
			if(s.rounds&&s.what!=What.loop) times/=s.rounds;
			void add(const Place q,Use use,bool reads,bool writes,double times){ if(q.len) to~=Used(q.over(rounds),use,reads,writes,times); }
			final switch(s.what){
				case What.loop: rounds=s.rounds; break;
				case What.end: rounds=1; break;
				case What.flip, What.swap:
					// Single qubits are looked at in any case.
					foreach(q;s.places[0..s.controls]) add(q,Use.gate,true,false,q.len==1?double.infinity:times);
					foreach(q;s.places[s.controls..$]) add(q,Use.gate,s.what==What.swap,true,times);
					break;
				// Each part is cleared by itself.
				case What.clear, What.ret, What.before, What.undo, What.undone: break;
				case What.call:
					const c=&program.subroutines[s.callee];
					if(c.controlled) add(s.argument(0)[0],Use.gate,true,false,double.infinity);
					if(looks[s.callee].isFound){
						const look=&looks[s.callee];
						foreach(q;indexIn(s,*look)) add(q,Use.gate,true,false,times);
						foreach(q;slice(s.argument(look.target.reg),look.target.at,look.target.len)) add(q,Use.gate,look.isExchange,true,times);
						if(look.table>=0) break;
						// All items together, of which one is used. They have to be in one part, with what is between them, and not in variables if
						// one is in several pieces.
						auto items=itemsIn(s,*look);
						bool isApart=items.length==1;
						if(items.all!(q=>q.reg==items[0].reg&&q.step==items[0].step)){
							if(!isApart) isApart=areApart(s,*look);
							const at=items.map!(q=>q.at).minElement, end=items.map!(q=>q.at+q.len).maxElement;
							items=[Place(at,end-at,items[0].step,items[0].reg)];
						}
						const each=times*words(look.first.len)/items.length;
						foreach(q;items) add(q,q.len>longest||!isApart?Use.place:Use.any,true,look.isExchange,each/words(q.len));
					}else if(!shapes[s.callee].isCompiled){
						foreach(k,e;c.effects) if(k!=c.temporary) foreach(q;s.argument(k)) add(q,Use.any,true,e!=Effect.reads,times);
					}else foreach(ref p;shapes[s.callee].parts) if(!p.isOwn) foreach(q;slice(s.argument(p.reg),p.at,p.len))
						add(q,p.isValue?Use.value:Use.place,p.isValue?p.isIn:p.isRead,p.isValue?p.isOut:p.isWritten,times);
					break;
			}
		}
		return to;
	}

	/// What the registers of a subroutine are cut into: qubits that something is done with together are in one part. That is in variables if this saves
	/// something: the words of a parameter may have to be fetched for that in each call, and to be put back, and otherwise that is so whenever
	/// something is done with them.
	private Part[] partsOf(size_t number){
		const f=&program.subroutines[number];
		const calls=max(counts.times[number],1);
		auto lists=new Used[][f.sizes.length];
		foreach(u;usesOf(number)){ u.times=min(u.times/calls,1); lists[u.q.reg]~=u; }
		static struct Run{ Part part; bool isPlaced; double times=0; }
		Part[] parts;
		foreach(r,list;lists) if(list.length&&!(f.controlled&&r==0)){
			// Between two of these, all qubits are used alike.
			auto cuts=list.map!(u=>[u.q.at,u.q.at+u.q.len]).join.sort.uniq.array;
			const n=cuts.length-1;
			size_t indexOf(long at){ return cuts.assumeSorted.lowerBound(at).length; }
			// How many of them go on after each of these, and how many of what kind there are.
			int[5][] kinds=new int[5][n+1];
			auto times=new double[n+1];
			times[]=0;
			foreach(ref u;list){
				const a=indexOf(u.q.at), b=indexOf(u.q.at+u.q.len);
				const isPlaced=u.use==Use.place||u.use==Use.gate&&u.q.len>longest;
				foreach(k,is_;[true,true,isPlaced,u.reads,u.writes]) if(is_){ kinds[a][k]++; kinds[k?b:b-1][k]--; }
				times[a]+=u.times*words(u.q.len);
			}
			foreach(k;1..n+1) foreach(j,ref x;kinds[k]) x+=kinds[k-1][j];
			Run[] runs;
			for(size_t k=0;k<n;k++){
				if(!kinds[k][1]) continue;
				Run x={Part(cast(int)r,cuts[k])};
				while(true){
					x.isPlaced|=kinds[k][2]>0;
					x.part.isRead|=kinds[k][3]>0;
					x.part.isWritten|=kinds[k][4]>0;
					x.times+=times[k];
					if(!kinds[k][0]||k+1==n) break;
					k++;
				}
				auto p=&x.part;
				p.len=cuts[k+1]-p.at;
				p.isFresh=r==f.temporary||!flow.unknown[number][r].overlaps(p.at,p.end);
				p.isWanted=r!=f.temporary&&flow.needed[number][r].overlaps(p.at,p.end);
				p.isOwn=p.isFresh&&!p.isWanted;
				if(p.len>(p.isOwn?longestOwn:longest)) x.isPlaced=true;
				auto last=runs.length?&runs[$-1]:null;
				// What fits into a word together with the one before is one with it if the calls treat it alike.
				if(last&&!x.isPlaced&&!last.isPlaced&&last.part.end==p.at&&last.part.len+p.len<=64&&last.part.isOwn==p.isOwn
					&&(p.isOwn||last.part.isWritten==p.isWritten&&last.part.isIn==p.isIn&&last.part.isOut==p.isOut)
				){
					last.part.extend(*p);
					last.times+=x.times;
				}else runs~=x;
			}
			foreach(ref x;runs){
				const p=&x.part, often=(p.isIn&&p.isOut||!p.isWritten?0.9:0.45)*words(p.len);
				if(!p.isOwn&&x.times<often&&!(isFetched[number][r]&&p.len<=few)) x.isPlaced=true;
			}
			// Not too many variables, and rather small ones.
			if(runs.map!(x=>x.isPlaced||x.part.isOwn?0:words(x.part.len)).sum>32) foreach(ref x;runs) if(!x.part.isOwn) x.isPlaced=true;
			long own=0;
			auto sizes=runs.filter!(x=>!x.isPlaced&&x.part.isOwn).map!(x=>x.part.len).array.sort;
			long largest=long.max;
			foreach(len;sizes){ own+=words(len); if(own>mostOwn){ largest=len-1; break; } }
			foreach(ref x;runs) if(x.part.isOwn&&x.part.len>largest) x.isPlaced=true;
			foreach(ref x;runs){
				x.part.isValue=!x.isPlaced;
				auto last=parts.length?&parts[$-1]:null;
				if(x.isPlaced&&last&&last.reg==r&&!last.isValue&&last.isOwn==x.part.isOwn) last.extend(x.part); else parts~=x.part;
			}
		}
		return parts;
	}

	// -- pieces -----------------------------------------------------------------------------

	/// Where a part has to be cut, from its first qubit on, and from where to where it stays in one part that is made of several pieces.
	private static struct Cuts{
		long[] at;
		long[2][] kept;

		void keep(long from,long end){
			long[2][] others;
			foreach(k;kept) if(k[1]<=from||end<=k[0]) others~=k; else{ from=min(from,k[0]); end=max(end,k[1]); }
			kept=others~[from,end];
		}
		bool isKept(long x)const{ return kept.any!(k=>k[0]<=x&&x<k[1]); }
		bool isWithin(long x)const{ return kept.any!(k=>k[0]<x&&x<k[1]); }
		/// The cuts that are left of a part with so many qubits.
		void finish(long len){
			at=(at~0~kept.map!(k=>k[0]).array~kept.map!(k=>k[1]).array).sort.uniq.filter!(x=>x<len&&!isWithin(x)).array;
		}
	}

	/// Cut the parts that are not in variables where the pieces end that they are made of in some call, so that each is in one piece in all calls. That
	/// is where one variable of the program ends and the next one begins, as a rule. But what has many pieces of the same size one after the other,
	/// such as something from each element of an array, stays together, as far as the subroutine itself takes it as one thing.
	private void findPieces(){
		enum many=16; // parts for which there is a table
		auto cuts=new Cuts[][shapes.length];
		foreach(k,ref s;shapes) cuts[k]=new Cuts[s.parts.length];
		// A subroutine only calls those before it.
		foreach_reverse(number,ref f;program.subroutines) if(auto body=bodies[number]){
			auto mine=&shapes[number];
			auto bounds=new long[][f.sizes.length];
			foreach(ref u;usesOf(number)) bounds[u.q.reg]~=[u.q.at,u.q.at+u.q.len];
			Part[] parts;
			foreach(i,ref p;mine.parts) parts~=p.isValue||p.isOwn?[p]:cut(p,cuts[number][i],bounds[p.reg],body,mine.isCompiled);
			mine.parts=parts;
			bool isInTable(const Part p){ return !p.isValue&&p.isWhole&&!p.isOwn; }
			if(parts.count!isInTable>many) foreach(ref p;parts) if(isInTable(p)) p.slot=mine.slots++;
			// What it gives to others.
			foreach(ref s;body) if(s.what==What.call&&!looks[s.callee].isFound) foreach(i,ref p;shapes[s.callee].parts){
				if(p.isValue||p.isOwn) continue;
				auto c=&cuts[s.callee][i];
				long done=0;
				foreach(q;slice(s.argument(p.reg),p.at,p.len)){
					if(f.controlled&&q.reg==0) c.at~=done;
					else foreach(ref x;mine.parts) if(x.reg==q.reg&&x.at<q.at+q.len&&q.at<x.end){
						const from=done+max(x.at-q.at,0);
						c.at~=from;
						if(!x.isWhole) c.keep(from,done+min(x.end-q.at,q.len));
					}
					done+=q.len;
				}
				if(c.at.length>2000) c.finish(p.len);
			}
		}
	}

	/// What `part` is cut into for `cuts`, if something begins or ends for the subroutine itself at `bounds`.
	private static Part[] cut(const Part part,ref Cuts cuts,long[] bounds,const Statement[] body,bool isCompiled){
		enum most=1<<15;
		cuts.finish(part.len);
		// What a loop goes through stays in one part.
		long rounds=1;
		foreach(ref s;body){
			if(s.what==What.loop) rounds=s.rounds;
			else if(s.what==What.end) rounds=1;
			else if(rounds>1) foreach(q;s.places) if(q.reg==part.reg&&q.step){
				const w=q.over(rounds), from=w.at-part.at, end=from+w.len;
				if(cuts.at.any!(x=>from<x&&x<end)) cuts.keep(from,end);
			}
		}
		cuts.finish(part.len);
		auto own=(0L~bounds.map!(x=>x-part.at).filter!(x=>0<x&&x<part.len).array).sort.uniq.array;
		auto at=(cuts.at~own).sort.uniq.filter!(x=>!cuts.isWithin(x)).array;
		long end(size_t j){ return j+1<at.length?at[j+1]:part.len; }
		long size(size_t j){ return end(j)-at[j]; }
		auto isLoose=at.map!(x=>cuts.isKept(x)).array;
		for(size_t first=0,next;first<at.length;first=next){
			next=first+1;
			while(next<at.length&&!own.assumeSorted.contains(at[next])) next++;
			// Up to four pieces that come again and again.
			for(size_t j=first;j<next;){
				size_t best=0;
				foreach(period;1..5){
					size_t n=0;
					while(j+period+n<next&&size(j+n)==size(j+period+n)) n++;
					if(n>=7*period) best=max(best,n+period);
				}
				isLoose[j..j+best]=true;
				j+=max(best,1);
			}
		}
		Part[] made;
		foreach(j,from;at){
			auto last=made.length?&made[$-1]:null;
			if(last&&(isLoose[j]?!last.isWhole:last.isWhole&&!cuts.at.assumeSorted.contains(from))){ last.len=part.at+end(j)-last.at; continue; }
			Part x=part;
			x.at=part.at+from;
			x.len=size(j);
			x.isWhole=!isLoose[j];
			made~=x;
		}
		// What is looked at in a few places only is not worth a parameter for each piece.
		const uses=isCompiled?body.map!(s=>s.places.count!(q=>q.reg==part.reg&&q.at<part.end&&part.at<q.at+q.len)).sum:most;
		if(made.length<=min(most,4+2*uses)) return made;
		Part x=part;
		x.isWhole=false;
		return [x];
	}
}

/// The qubits of the number that a call looks for, and where all items are that it may mean.
Place[] indexIn(const ref Statement s,const ref Look look){
	Place[] to;
	foreach(q;look.index[0..min(62,$)]){
		const p=slice(s.argument(q.reg),q.at,1)[0];
		auto last=to.length?&to[$-1]:null;
		if(last&&last.reg==p.reg&&last.step==p.step&&last.at+last.len==p.at) last.len++; else to~=p;
	}
	return to;
}
Place[] itemsIn(const ref Statement s,const ref Look look){ /// ditto
	const end=look.placeOf((1L<<look.away.length)-1)+look.first.len;
	return slice(s.argument(look.first.reg),look.first.at,end-look.first.at);
}

/// Whether each item is in one piece, if there are not too many of them to see.
bool areApart(const ref Statement s,const ref Look look){
	return look.count<=4096&&iota(look.count).all!(k=>slice(s.argument(look.first.reg),look.placeOf(k),look.first.len).length==1);
}

/// `len` qubits from `at` on of what `places` are together.
Place[] slice(const Place[] places,long at,long len){
	Place[] to;
	foreach(q;places){
		if(len<=0) break;
		if(at>=q.len){ at-=q.len; continue; }
		const n=min(len,q.len-at);
		to~=Place(q.at+at,n,q.step,q.reg);
		len-=n;
		at=0;
	}
	return to;
}

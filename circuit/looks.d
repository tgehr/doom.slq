// SPDX-License-Identifier: GPL-2.0-or-later
//
// Subroutines that look for one item of many, in an array or in a table, and add it somewhere or exchange it with something. In a circuit this takes a
// tree of subroutines, each with a few gates for every bit of the item's number. Here it is found out what these come to, by going through a
// subroutine with each value of the bits that it uses itself, so that compiled code can go to the item at once.
module circuit.looks;

import circuit.program;
import std.algorithm: all, any, canFind, countUntil, map, max, sort;
import std.array: array;

/// What a subroutine does if its control, where it has one, is |1⟩.
struct Look{
	bool isFound;
	bool isExchange; // the item and what is in `target` change places; otherwise the item is added there
	Place[] index; // the qubits of the item's number, from the lowest bit on
	long[] away; // how much further away an item is for each of these
	long count; // how many items there are
	int[] beyond; // which ones greater numbers mean, from `count` on, or -1 for none; null if all of them mean none
	int table=-1; // where the items are, if not in a parameter
	Place first; // the first item; all have its length
	Place target;

	/// Where item `number` begins.
	long placeOf(long number)const{
		long at=first.at;
		foreach(k,x;away) if(number>>k&1) at+=x;
		return at;
	}
	private bool isLike(const Look other)const{
		return isExchange==other.isExchange&&table==other.table&&first.len==other.first.len&&first.reg==other.first.reg&&target==other.target;
	}
}

/// What the subroutines are.
Look[] looksOf(const ref Program program){
	auto looks=new Look[program.subroutines.length];
	foreach(k,ref f;program.subroutines) if(k<program.main) looks[k]=f.table>=0?ofTable(program,f):Finder(program,f,looks,k).look;
	return looks;
}

private:

Look ofTable(const ref Program program,const ref Subroutine f){
	const first=f.controlled?1:0, width=f.sizes[f.target];
	Look look={isFound: true,table: f.table,first: Place(0,width,0,-1),count: program.tables[f.table].length/width,target: Place(0,width,0,f.target)};
	// Greater numbers than there are have more bits.
	if(f.target>first) foreach(k;0..f.sizes[first]){ look.index~=Place(k,1,0,first); look.away~=k<40?width<<k:0; }
	return look;
}

struct Finder{
	private const(Program)* program;
	private const(Subroutine)* f;
	private const(Look)[] looks;
	private Statement[] body;
	private Place[] direct; // the qubits that decide what happens, one by one
	private enum mostBits=18, mostDirect=8, mostPieces=4096;

	/// What is in a qubit of `t`: 0, 1, or a bit of an item that has been looked up.
	private static struct Cell{ enum item=2; ubyte what; long at; }
	private Cell[] cells;
	private Look row; // this item

	this(const ref Program program,const ref Subroutine f,const Look[] looks,size_t number){
		this.program=&program;
		this.f=&f;
		this.looks=looks;
		body=program.statements(number);
	}

	Look look(){
		Look none;
		if(body.length>100||f.sizes.length<3) return none;
		foreach(ref s;body) switch(s.what){
			case What.call: if(!looks[s.callee].isFound||s.flag) return none; break;
			case What.flip, What.swap, What.clear: if(s.places.any!(q=>q.step!=0)) return none; break;
			case What.ret: if(s.places.length) return none; break;
			default: return none;
		}
		// What is looked at on the way is one of these, but not what goes to the target.
		foreach(ref s;body) if(s.what==What.flip||s.what==What.swap){
			const isLast=s.what==What.flip&&s.places[$-1].reg!=f.temporary;
			if(isLast&&!s.controls) return none;
			foreach(q;s.places[0..s.controls-isLast]){
				if(q.len!=1) return none;
				if(q.reg!=f.temporary&&!(f.controlled&&q.reg==0)&&!direct.canFind(q)) direct~=q;
			}
		}
		if(direct.length>mostDirect) return none;
		auto found=new Look[1UL<<direct.length];
		foreach(v,ref each;found) if(!follow(v,each)) return none;
		return together(found);
	}

	/// Go through the subroutine with these values of `direct`. It is false if that is not understood.
	private bool follow(size_t v,out Look found){
		cells=new Cell[f.temporary<0?0:f.sizes[f.temporary]];
		row=Look.init;
		/// 0, 1, or something else.
		int valueOf(const Place q){
			if(f.controlled&&q.reg==0) return 1;
			if(q.reg==f.temporary) return cells[q.at].what;
			const k=direct.countUntil(q);
			return k<0?2:v>>k&1;
		}
		foreach(ref s;body) final switch(s.what){
			case What.flip, What.swap:
				const to=s.places[$-1], isLast=s.what==What.flip&&to.reg!=f.temporary;
				bool on=true;
				foreach(k,q;s.places[0..s.controls-isLast]){ const x=valueOf(q); if(x>1) return false; on&=x==(s.ones>>k&1); }
				if(s.what==What.flip&&!isLast){
					if(on) foreach(ref x;cells[to.at..to.at+to.len]){ if(x.what>1) return false; x.what^=1; }
					break;
				}
				if(!on) break;
				if(isLast){
					const from=s.places[s.controls-1];
					if(!(s.ones>>s.controls-1&1)||from.len!=to.len||found.isFound) return false;
					if(from.reg!=f.temporary){ found=Look(true,false,null,null,1,null,-1,from,to); break; }
					// An item, or a part of one, from `t`.
					const x=cells[from.at];
					foreach(k,y;cells[from.at..from.at+from.len]) if(y.what!=Cell.item||y.at!=x.at+k) return false;
					found=row;
					found.first.at+=x.at;
					found.first.len=from.len;
					found.target=to;
					break;
				}
				const from=s.places[$-2];
				if(from.reg==f.temporary&&to.reg==f.temporary){
					foreach(k;0..to.len){ const x=cells[from.at+k]; cells[from.at+k]=cells[to.at+k]; cells[to.at+k]=x; }
					break;
				}
				if(from.reg==f.temporary||to.reg==f.temporary||found.isFound) return false;
				found=Look(true,true,null,null,1,null,-1,from,to);
				break;
			case What.call:
				const c=&program.subroutines[s.callee], each=&looks[s.callee];
				if(c.controlled){ const x=valueOf(s.argument(0)[0]); if(x>1) return false; if(!x) break; }
				Place here(const Place q){
					long at=q.at;
					foreach(p;s.argument(q.reg)){ if(at<p.len) return at+q.len<=p.len?Place(p.at+at,q.len,0,p.reg):Place(0,0,0,-1); at-=p.len; }
					return Place(0,0,0,-1);
				}
				Look x={
					isFound: true,isExchange: each.isExchange,away: each.away.dup,count: each.count,beyond: each.beyond.dup,table: each.table,first: each.first
				};
				foreach(q;each.index){
					const p=here(q);
					if(p.reg<0||p.reg==f.temporary||f.controlled&&p.reg==0) return false;
					x.index~=p;
				}
				if(x.table<0){
					// Where the items are here, and how far from each other, if that goes by the bits of their numbers as well.
					Place item(long k){ return here(Place(each.placeOf(k),each.first.len,0,each.first.reg)); }
					x.first=item(0);
					if(x.first.reg<0||x.first.reg==f.temporary) return false;
					const end=each.placeOf((1L<<each.away.length)-1)+each.first.len;
					if(here(Place(each.first.at,end-each.first.at,0,each.first.reg)).reg<0){
						if(each.count>mostPieces) return false;
						foreach(k,ref y;x.away) y=1L<<k<each.count?item(1L<<k).at-x.first.at:0;
						foreach(k;0..each.count) if(item(k)!=Place(x.placeOf(k),x.first.len,0,x.first.reg)) return false;
					}
				}
				x.target=here(each.target);
				if(x.target.reg<0) return false;
				if(x.target.reg!=f.temporary){ if(found.isFound) return false; found=x; break; }
				if(x.isExchange||row.isFound) return false;
				foreach(k,ref y;cells[x.target.at..x.target.at+x.target.len]){ if(y.what) return false; y=Cell(Cell.item,k); }
				row=x;
				break;
			case What.clear:
				foreach(q;s.places){ if(q.reg!=f.temporary) return false; cells[q.at..q.at+q.len]=Cell.init; }
				break;
			case What.ret: break;
			case What.loop, What.end, What.before, What.undo, What.undone: return false;
		}
		return true;
	}

	/// What it is as a whole, if this is what it comes to for each value of `direct`.
	private Look together(Look[] found){
		Look none;
		if(!found[0].isFound) return none;
		// Of two places that are exchanged, the one that is the same each time is the target.
		if(found[0].isExchange){
			auto target=found[0].target;
			if(!found.all!(x=>!x.isFound||x.target==target||!x.index.length&&x.first==target)) target=found[0].first;
			foreach(ref x;found) if(x.isFound&&x.target!=target){
				if(x.index.length||x.first!=target) return none;
				x.first=x.target;
				x.target=target;
			}
		}
		if(!found.all!(x=>!x.isFound||x.isLike(found[0]))) return none;
		auto index=direct.dup;
		foreach(ref x;found) foreach(q;x.index) if(!index.canFind(q)) index~=q;
		if(index.length>mostBits) return none;
		/// Where the item is that these qubits mean, or -1.
		long placeOf(size_t bits){
			const x=&found[bits&(1UL<<direct.length)-1];
			if(!x.isFound) return -1;
			long n=0;
			foreach(k,q;x.index) n|=(bits>>index.countUntil(q)&1)<<k;
			if(n>=x.count) n=x.beyond?x.beyond[n-x.count]:-1;
			return n<0?-1:x.placeOf(n);
		}
		Look all=found[0];
		all.first.at=placeOf(0);
		if(all.first.at<0) return none;
		// The qubits in the order of how far away they are.
		auto away=new long[index.length];
		foreach(k,ref x;away){ const at=placeOf(1UL<<k); x=at<0?long.max:at-all.first.at; if(x<=0) return none; }
		auto order=new size_t[index.length];
		foreach(k,ref x;order) x=k;
		order.sort!((a,b)=>away[a]<away[b]);
		all.index=order.map!(k=>index[k]).array;
		all.away=order.map!(k=>away[k]==long.max?0:away[k]).array;
		all.beyond=null;
		const numbers=1UL<<index.length;
		size_t bitsOf(size_t number){ size_t bits=0; foreach(k,x;order) bits|=(number>>k&1)<<x; return bits; }
		all.count=0;
		while(all.count<numbers&&placeOf(bitsOf(all.count))==all.placeOf(all.count)) all.count++;
		if(all.count==numbers) return all;
		// Others, as far as they mean one of these.
		int[long] known;
		foreach(k;0..all.count) known[all.placeOf(k)]=cast(int)k;
		auto beyond=new int[numbers-all.count];
		foreach(k,ref item;beyond){
			const at=placeOf(bitsOf(all.count+k));
			if(at>=0&&at !in known) return none;
			item=at<0?-1:known[at];
		}
		if(beyond.any!(x=>x>=0)) all.beyond=beyond;
		return all;
	}
}

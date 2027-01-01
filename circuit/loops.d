// SPDX-License-Identifier: GPL-2.0-or-later
//
// Loops in compiled code: a loop on single qubits is done for all rounds at once if none of its statements needs more of the rounds before it than
// what a carry needs, and other short loops are written out.
module circuit.loops;

import circuit.program;
import std.algorithm: all, map;
import std.array: appender, array;

/// What statement `by` of a loop has done `off` rounds from here.
struct Seen{ int by; long off; }
/// A statement, and for each of its controls what it sees of what the others have done. One control can see what the statement itself has done in the
/// round before, as in a carry: that is `own`, and `ownOff` says from which side it comes.
struct Family{ int statement; Seen[][] seen; int own=-1; long ownOff; }

/// The statements of a loop in an order in which each can do all rounds at once, or nothing.
Family[] familiesOf(const Statement[] inner,long rounds){
	if(rounds>64||inner.length>32) return null;
	int way=0;
	foreach(ref s;inner){
		if(s.what!=What.flip||!s.controls) return null;
		foreach(q;s.places){
			// All go the same way, and what they go through fits into a word.
			if(q.len!=1||(rounds-1)*abs(q.step)+1>64) return null;
			if(q.step){ if(way&&(q.step>0)!=(way>0)) return null; way=q.step>0?1:-1; }
		}
	}
	if(!way) return null;
	auto families=new Family[inner.length];
	foreach(p,ref s;inner){
		auto f=&families[p];
		f.statement=cast(int)p;
		f.seen=new Seen[][s.controls];
		foreach(k,c;s.places[0..$-1]) foreach(q,ref other;inner){
			const t=other.places[$-1];
			if(t.reg!=c.reg) continue;
			if(t.step!=c.step||!t.step){
				if(c.over(rounds).overlaps(t.over(rounds))) return null;
				continue;
			}
			if((c.at-t.at)%t.step) continue;
			const off=(c.at-t.at)/t.step; // what is looked at in round `i` is changed in round `i+off`
			if(off>=rounds||off<=-rounds||off>0||off==0&&q>=p) continue;
			if(q!=p){ f.seen[k]~=Seen(cast(int)q,way*off); continue; }
			if(f.own>=0||off!=-1) return null;
			f.own=cast(int)k;
			f.ownOff=way*off;
		}
	}
	// Each one after those that it needs.
	auto order=appender!(Family[]);
	auto isDone=new bool[inner.length];
	while(order[].length<inner.length){
		const before=order[].length;
		foreach(p,ref f;families) if(!isDone[p]&&f.seen.all!(list=>list.all!(x=>isDone[x.by]))){ isDone[p]=true; order~=f; }
		if(order[].length==before) return null;
	}
	return order[];
}
long abs(long x){ return x<0?-x:x; }

/// Where the loop ends that begins at `k`.
size_t endOf(const Statement[] body,size_t k){ while(body[k].what!=What.end) k++; return k; }

/// `body` with its short loops written out, but for those that are done for all rounds at once. Then `rounds` says how many of a statement have been
/// counted together.
Statement[] expanded(Statement[] body){
	enum most=128; // statements that a loop is written out for
	auto to=appender!(Statement[]);
	for(size_t k=0;k<body.length;k++){
		if(body[k].what!=What.loop){ to~=body[k]; continue; }
		const end=endOf(body,k), rounds=body[k].rounds;
		auto inner=body[k+1..end];
		if(inner.length*rounds>most||familiesOf(inner,rounds).length) to~=body[k..end+1];
		else foreach(i;0..rounds) foreach(s;inner){
			s.rounds=rounds;
			s.places=s.places.map!(q=>Place(q.at+q.step*i,q.len,0,q.reg)).array;
			to~=s;
		}
		k=end;
	}
	return to[];
}

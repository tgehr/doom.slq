// SPDX-License-Identifier: GPL-2.0-or-later
//
// Writes subroutines as D code, with their qubits where parts.d has put them.
module circuit.compiler;

import circuit.looks: Look;
import circuit.loops;
import circuit.parts;
import circuit.program;
import std.algorithm: all, any, canFind, countUntil, map, max, min, sort, sum, uniq;
import std.array: appender, array, join;
import std.conv: text;
import std.exception: enforce;
import std.format: format;
import std.range: iota;

/// How often a subroutine runs, and so how much of the compiler's time it is worth: again and again, about once in a step, or now and then.
enum Pace: ubyte{ often, once, seldom }

/// The modules compiled0, compiled1 and so on, which can be compiled at the same time: so many for each pace, and the last ones also have what the
/// interpreter calls.
string[] sourceOf(Layout layout,const Pace[] paces,const int[3] counts){
	enum small=2000; // letters of a subroutine that each module has for itself, if that calls nothing
	enum large=100_000; // letters of one on which the compiler would spend minutes, so it is not optimized
	const n=layout.shapes.length;
	auto isEntered=new bool[n];
	foreach(k,ref f;layout.program.subroutines) if(f.table<0&&!layout.shapes[k].isCompiled&&!layout.shapes[k].isLook)
		foreach(ref s;layout.program.statements(k)) if(s.what==What.call) isEntered[s.callee]=true;
	auto texts=new string[n], heads=new string[n], entries=new string[n];
	auto called=new int[][n], looked=new int[][n];
	// A table that says for some looks which item a number means that is too great.
	string beyond(size_t k){
		const look=&layout.looks[k];
		return format("immutable(%s)[%s] beyond%s",look.count>short.max?"int":"short",look.beyond.length,k);
	}
	foreach_reverse(k,ref s;layout.shapes) if(s.isLook){
		if(isEntered[k]) entries[k]=(new Writer(layout,k)).entryOfLook;
		if(layout.looks[k].beyond&&(isEntered[k]||looked.any!(list=>list.canFind(k))))
			entries[k]=format("extern(C) __gshared %s=[%(%s,%)];\n",beyond(k),layout.looks[k].beyond)~entries[k];
	}else if(s.isCompiled){
		auto w=new Writer(layout,k);
		heads[k]=w.head;
		texts[k]=w.code;
		if(isEntered[k]) entries[k]=(new Writer(layout,k)).entry;
		foreach(ref x;layout.bodies[k]) if(x.what==What.call){
			if(layout.shapes[x.callee].isCompiled) called[k]~=x.callee;
			if(layout.looks[x.callee].beyond) looked[k]~=x.callee;
		}
	}
	string[] modules;
	foreach(pace;[Pace.often,Pace.once,Pace.seldom]){
		const count=counts[pace], isLast=pace==Pace.seldom;
		bool isOwn(size_t k){ return pace==(texts[k].length>large?Pace.seldom:paces[k]); }
		size_t lengthIn(size_t k){ return (isOwn(k)?texts[k].length:0)+(isLast?entries[k].length:0); }
		size_t whole, k;
		foreach(i;0..n) whole+=lengthIn(i);
		foreach(number;0..count){
			auto to=appender!string;
			to~=format("module compiled%s;\nimport circuit.qubits;\nnothrow @nogc:\n",modules.length);
			const isFirst=!modules.length;
			foreach(each;["typeof(Given.enter) enter","const(const(ulong)*)* tables","long one","long free"])
				to~=format("extern(C) %s __gshared %s;\n",isFirst?"export":"extern",each);
			if(isFirst) to~="export extern(C) void setUp(const(Given)* g){ enter=g.enter; tables=g.tables; top=cast(ubyte*)g.top; "
				~"one=g.one; free=g.free; }\n";
			auto isNeeded=new bool[n], isHere=new bool[n];
			void need(size_t k){ foreach(list;[called[k],looked[k]]) foreach(c;list) isNeeded[c]=true; }
			for(size_t have=0;k<n&&(have*count<whole||number+1==count);k++) if(const length=lengthIn(k)){
				have+=length;
				const isLook=layout.shapes[k].isLook;
				if(isOwn(k)||isLook) isHere[k]=true; else isNeeded[k]=true;
				if(isHere[k]&&!isLook){
					need(k);
					to~=format("/// %s\nextern(C) void n%s%s\n",layout.program.subroutines[k].name,k,texts[k]);
				}
				if(isLast) to~=entries[k];
			}
			bool isCopied(size_t c){
				const s=&layout.shapes[c];
				return pace==Pace.often&&isNeeded[c]&&!isHere[c]&&!s.isLook&&texts[c].length<=small&&!called[c].length&&!s.needsFrame;
			}
			foreach(c;0..n) if(isCopied(c)){ need(c); to~=format("private void n%s%s\n",c,texts[c]); }
			foreach(c;0..n) if(isNeeded[c]&&!isHere[c]&&!isCopied(c))
				to~=layout.shapes[c].isLook?format("extern(C) extern __gshared %s;\n",beyond(c)):format("extern(C) void n%s%s;\n",c,heads[c]);
			modules~=to[];
		}
	}
	return modules;
}

private:

/// A place in one part. In round `i` of the loop around it, it starts at `at+step*i`, and if there is `more` in the code, that comes to it. Part -1 is
/// the control of a subroutine, which is only called where that is |1⟩, and part -2 the register `name`, which the code has put together.
struct Spot{
	int part; long at, len; int step;
	string more, name;
	bool isMoving()const{ return step||more.length; }
}

/// Writes one subroutine.
final class Writer{
	private Layout layout;
	private size_t number;
	private const(Subroutine)* f;
	private const(Shape)* shape;
	private typeof(appender!string()) to;
	private int names; // of variables so far
	private bool isInLoop;
	private string[] tops; // of the lists that have been made for a call

	this(Layout layout,size_t number){
		this.layout=layout;
		this.number=number;
		f=&layout.program.subroutines[number];
		shape=&layout.shapes[number];
		to=appender!string;
	}
	private void put(A...)(string what,A values){ to~="\t"; static if(A.length) to~=format(what,values); else to~=what; to~="\n"; }
	private string name(){ return text("v",names++); }

	private static string typeOf(const ref Part p){ return p.isWord?"ulong":p.isValue?format("ulong[%s]",(p.len+63)/64+1):p.isWhole?"long":"const(Ref)*"; }

	/// The parameters.
	string head(){
		string[] given;
		if(shape.slots) given~="const(long)* slots";
		foreach(k,ref p;shape.parts) if(!p.isOwn&&p.slot<0)
			given~=format("%s%s p%s",!p.isValue?"":p.isOut?"ref ":!p.isWord&&!p.isWritten?"ref const ":"",typeOf(p),k);
		if(shape.needsFrame) given~="long frame";
		return format("(%-(%s,%))",given);
	}

	string code(){
		to~=head~"{\n";
		foreach(k,ref p;shape.parts) if(p.isOwn){ if(p.isValue) put("%s p%s=0;",typeOf(p),k); else put("const p%s=frame+%s;",k,p.home); }
		auto body=layout.bodies[number];
		for(size_t k=0;k<body.length;k++){
			if(body[k].what!=What.loop){ statement(body[k]); continue; }
			const end=endOf(body,k), rounds=body[k].rounds;
			auto inner=body[k+1..end];
			if(auto order=familiesOf(inner,rounds)) atOnce(inner,order,rounds);
			else{
				put("for(long i=0;i<%s;i++){",rounds);
				isInLoop=true;
				foreach(ref s;inner) statement(s);
				isInLoop=false;
				put("}");
			}
			k=end;
		}
		// What is not of `t` is still there.
		foreach(k,ref p;shape.parts) if(p.isOwn&&!p.isValue&&p.reg!=f.temporary) put(p.len>64?"clearAll(p%s,%s);":"wipe(p%s,%s);",k,p.len);
		to~="}\n";
		return to[];
	}

	/// What the interpreter calls. It is false if a part is not in one piece that has to be.
	string entry(){
		to~=format("extern(C) export bool e%s(const(const(Ref)*)* g){\n",number);
		string[] given, pieces;
		if(shape.slots){
			foreach(ref p;shape.parts) if(p.slot>=0) pieces~=format("Piece(%s,%s,0,%s)",p.at,p.len,p.reg);
			put("static immutable Piece[%s] l=[%-(%s,%)];",pieces.length,pieces);
			put("long[%s] slots=void;",pieces.length);
			put("if(!firstOf(slots.ptr,l.ptr,%s,g)) return false;",pieces.length);
			given~="slots.ptr";
		}
		auto after=appender!string;
		foreach(k,ref p;shape.parts) if(!p.isOwn&&p.slot<0){
			if(!p.isValue){
				put("const r%s=part(g[%s],%s,%s);",k,p.reg,p.at,p.len);
				if(p.isWhole) put("if(r%s.list!is null) return false;",k);
				given~=format(p.isWhole?"r%s.base":"&r%s",k);
				continue;
			}
			put("%s v%s=0;",typeOf(p),k);
			for(long at=0;at<p.len;at+=64){
				const part=p.isWord?"":format("[%s]",at/64);
				if(p.isIn) put("v%s%s=get(g[%s],%s,%s);",k,part,p.reg,p.at+at,min(64,p.len-at));
				if(p.isOut) after~=format("\tflip(g[%s],%s,%s,v%s%s^o%s%s);\n",p.reg,p.at+at,min(64,p.len-at),k,part,k,part);
			}
			if(p.isOut) put("const o%s=v%s;",k,k);
			given~=text("v",k);
		}
		if(shape.needsFrame) given~="free";
		put("n%s(%-(%s,%));",number,given);
		to~=after[];
		put("return true;");
		to~="}\n";
		return to[];
	}

	/// The same for what only looks for an item, as if that were called by something that has all its parameters as registers.
	string entryOfLook(){
		Subroutine own={name: f.name,sizes: f.sizes.dup,temporary: f.temporary};
		Shape mine;
		Statement s={what: What.call,callee: cast(int)number};
		to~=format("extern(C) export bool e%s(const(const(Ref)*)* g){\n",number);
		foreach(r,size;f.sizes){
			mine.parts~=Part(cast(int)r,0,size,false,false,false);
			s.places~=Place(0,size,0,cast(int)r);
			s.counts~=1;
			put("const p%s=g[%s];",r,r);
		}
		f=&own;
		shape=&mine;
		look(s,layout.looks[number]);
		put("return true;");
		to~="}\n";
		return to[];
	}

	// -- places ----------------------------------------------------------------------------

	private Spot spot(const Place q){
		if(f.controlled&&q.reg==0) return Spot(-1,0,1);
		foreach(k,ref p;shape.parts) if(p.reg==q.reg&&p.at<=q.at&&q.at<p.end) return Spot(cast(int)k,q.at-p.at,q.len,q.step);
		throw new Exception(text("no part for ",q," in ",f.name));
	}
	/// These places, each cut where a part ends.
	private Spot[] spots(const Place[] places){
		Spot[] all;
		foreach(q;places) for(long at=q.at,end=q.at+q.len;at<end;){
			auto x=spot(Place(at,end-at,q.step,q.reg));
			if(x.part>=0) x.len=min(x.len,shape.parts[x.part].len-x.at);
			enforce(x.len==q.len||!q.step,text("a part ends within ",q," in ",f.name));
			all~=x;
			at+=x.len;
		}
		return all;
	}
	/// What there are parts for in `places`.
	private Spot[] known(const Place[] places){
		Spot[] all;
		foreach(q;places) foreach(k,ref p;shape.parts) if(p.reg==q.reg){
			const from=max(p.at,q.at), end=min(p.end,q.at+q.len);
			if(from<end) all~=Spot(cast(int)k,from-p.at,end-from);
		}
		return all;
	}

	/// Where a part begins that is in one piece among the qubits.
	private string base(int part){ return part<0?"one":shape.parts[part].slot>=0?format("slots[%s]",shape.parts[part].slot):text("p",part); }
	private static string sum(long at,int step){ return step?format("%s+%s*i",at,step):text(at); }
	private static string sum(Spot q,long from=0){ return sum(q.at+from,q.step)~(q.more.length?"+"~q.more:""); }
	private string placeOf(Spot q,long from=0){ return !q.isMoving&&!(q.at+from)?base(q.part):format("%s+%s",base(q.part),sum(q,from)); }
	private bool isValue(Spot q){ return q.part==-1||q.part>=0&&shape.parts[q.part].isValue; }
	private bool isFar(Spot q){ return q.part==-2||q.part>=0&&!isValue(q)&&!shape.parts[q.part].isWhole; }
	private static string nameOf(Spot q){ return q.part==-2?q.name:text("p",q.part); }
	/// These qubits as a `Ref`.
	private string refTo(Spot q){ return isFar(q)?format("part(%s,%s,%s)",nameOf(q),sum(q),q.len):format("Ref(%s)",placeOf(q)); }
	/// How many qubits of `q` from `from` on are in one word, `most` at most.
	private long within(Spot q,long from,long most){
		const n=min(64,most);
		return q.part<0||!isValue(q)||q.isMoving?n:min(n,64-(q.at+from)%64);
	}

	private static string mask(long n){ return n>=64?"~0UL":format("0x%xUL",(1UL<<n)-1); }
	/// Bits of a word that has `len` of them.
	private static string cut(string word,long at,long n,long len){
		if(!at&&n>=len) return word;
		return at+n>=len?format("(%s>>%s)",word,at):at?format("(%s>>%s&%s)",word,at,mask(n)):format("(%s&%s)",word,mask(n));
	}
	/// Up to 64 bits from `at` on of a variable with `len` of them.
	private static string cutOf(string variable,long at,long n,long len){
		if(len<=64) return cut(variable,at,n,len);
		const w=at/64, s=at%64;
		string word(long k,long from,long n){ return cut(format("%s[%s]",variable,k),from,n,min(64,len-64*k)); }
		return s+n<=64?word(w,s,n):format("(%s|%s<<%s)",word(w,s,64-s),word(w+1,0,s+n-64),64-s);
	}

	/// `n` qubits from qubit `from` of a place on, up to 64, as a number.
	private string bits(Spot q,long from,long n){
		if(q.part==-1) return "1UL";
		if(isFar(q)) return format("get(%s,%s,%s)",nameOf(q),sum(q,from),n);
		const p=&shape.parts[q.part];
		if(!p.isValue) return n==1?format("bit(%s)",placeOf(q,from)):format("load(%s,%s)",placeOf(q,from),n);
		if(!q.isMoving) return cutOf(text("p",q.part),q.at+from,n,p.len);
		return p.isWord?format("(p%s>>(%s)&%s)",q.part,sum(q,from),mask(n)):format("wordOf(p%s.ptr,%s,%s)",q.part,sum(q,from),n);
	}
	/// The same of what several places are together.
	private string bits(const Spot[] places,long from,long n){
		string[] terms;
		long done=0;
		foreach(q;places){
			if(from>=q.len){ from-=q.len; continue; }
			if(done>=n) break;
			const m=min(n-done,q.len-from), b=bits(q,from,m);
			terms~=done?format("%s<<%s",b,done):b;
			done+=m;
			from=0;
		}
		return terms.length==1?terms[0]:format("(%-(%s|%))",terms);
	}
	/// Negate those of these qubits for which `v` has a 1. They are in one word, and `v` has no others.
	private void turn(Spot q,long from,long n,string v){
		if(isFar(q)){ put("flip(%s,%s,%s,%s);",nameOf(q),sum(q,from),n,v); return; }
		const p=&shape.parts[q.part];
		if(!p.isValue){ if(n==1) put("turnBit(%s,%s);",placeOf(q,from),v); else put("turn(%s,%s,%s);",placeOf(q,from),n,v); }
		else if(!q.isMoving) put("%s^=(%s)<<%s;",wordIn(q,from),v,(q.at+from)%64);
		else if(p.isWord) put("p%s^=(%s)<<(%s);",q.part,v,sum(q,from));
		else put("turnWord(p%s.ptr,%s,%s,%s);",q.part,sum(q,from),n,v);
	}
	private string wordIn(Spot q,long from){ return shape.parts[q.part].isWord?text("p",q.part):format("p%s[%s]",q.part,(q.at+from)/64); }
	/// Negate qubits of several places, by `v` of the numbers of the first one and how many, which are in one word.
	private void turnAll(const Spot[] places,scope string delegate(long done,long n) v,long most=64){
		long done=0;
		foreach(q;places) for(long k=0;k<q.len;){
			const n=min(within(q,k,q.len-k),most-done%most);
			turn(q,k,n,v(done,n));
			k+=n;
			done+=n;
		}
	}

	// -- statements --------------------------------------------------------------------------

	private void statement(const ref Statement s){
		final switch(s.what){
			case What.flip, What.swap: gate(s); break;
			case What.call: call(s); break;
			case What.clear:
				foreach(x;known(s.places)){
					if(!isValue(x)){ put(x.len<=64?"wipe(%s,%s);":"clearAll(%s,%s);",placeOf(x),x.len); continue; }
					for(long k=0;k<x.len;){
						const n=within(x,k,x.len-k);
						put("%s&=~(%s<<%s);",wordIn(x,k),mask(n),(x.at+k)%64);
						k+=n;
					}
				}
				break;
			case What.ret: break;
			case What.loop, What.end, What.before, What.undo, What.undone: throw new Exception(text("not a statement in ",f.name));
		}
	}

	/// What single qubits among the controls say: 1 if all are as they should be, and nothing if there are none, or "0" if that cannot be. The others
	/// are added to `wide`.
	private string condition(const ref Statement s,ref Spot[] wide,ref bool[] ones){
		string[] terms;
		foreach(k,q;s.places[0..s.controls]){
			const one=(s.ones>>k&1)!=0;
			auto x=spot(q);
			if(x.part<0){ if(one) continue; return "0"; }
			if(q.len>1){ wide~=x; ones~=one; }
			else terms~=one?bits(x,0,1):format("(%s^1)",bits(x,0,1));
		}
		return terms.join("&");
	}

	private void gate(const ref Statement s){
		// Where a part ends within one of the places, all of them are cut.
		const length=s.places[$-1].len;
		if(length>1&&!isInLoop){
			long[] cuts=[0,length];
			foreach(q;s.places) if(q.len>1){ long at=0; foreach(x;spots([q])){ cuts~=at; at+=x.len; } }
			cuts=cuts.sort.uniq.array;
			if(cuts.length>2){
				foreach(k;1..cuts.length){
					Statement x={what: s.what,controls: s.controls,ones: s.ones};
					foreach(q;s.places) x.places~=q.len>1?Place(q.at+cuts[k-1],cuts[k]-cuts[k-1],0,q.reg):q;
					gate(x);
				}
				return;
			}
		}
		Spot[] wide;
		bool[] ones;
		const on=condition(s,wide,ones);
		if(on=="0") return;
		const isSwap=s.what==What.swap;
		auto a=spot(s.places[s.controls]), b=spot(s.places[$-1]);
		const isLong=a.len>256&&!isValue(a)&&!isValue(b)&&!wide.any!(q=>isValue(q));
		const isBranch=on.length&&a.len>1&&(!isValue(a)||!isValue(b)||wide.any!(q=>!isValue(q)));
		if(isLong||isBranch) put(on.length?format("if(%s){",on):"{");
		scope(success) if(isLong||isBranch) put("}");
		if(isLong){
			put("const a=%s, b=%s;",refTo(a),refTo(b));
			foreach(k,q;wide) put("const c%s=%s;",k,refTo(q));
			string more="null,0";
			if(wide.length){
				put("const Wide[%s] w=[%-(%s,%)];",wide.length,wide.length.iotaText(k=>format("Wide(&c%s,0,%s)",k,ones[k])));
				more=format("w.ptr,%s",wide.length);
			}
			put(isSwap?"swapWide(&a,0,&b,0,%s,%s);":"flipWide(&a,0,%s,%s);",a.len,more);
			return;
		}
		// Of two that change places, the one that has to be looked up is changed first.
		if(isSwap&&isFar(b)&&!isFar(a)){ const x=a; a=b; b=x; }
		for(long k=0;k<a.len;){
			const n=within(b,k,within(a,k,a.len-k));
			scope(success) k+=n;
			if(isSwap&&isFar(a)&&!wide.length&&(isBranch||!on.length)){
				const v=name;
				put("const %s=trade(%s,%s,%s,%s);",v,nameOf(a),sum(a,k),n,bits(b,k,n));
				turn(b,k,n,v);
				continue;
			}
			string[] terms;
			foreach(j,q;wide) terms~=(ones[j]?"":"~")~bits(q,k,n);
			if(isSwap) terms~=format("(%s^%s)",bits(a,k,n),bits(b,k,n));
			else if(!ones.canFind(true)&&(a.len>1||!on.length)) terms~=mask(n); // there is nothing that has no others
			if(on.length&&!isBranch) terms~=a.len==1?on:format("-(%s)",on);
			auto v=terms.join("&");
			if(isSwap){ const x=name; put("const %s=%s;",x,v); v=x; turn(b,k,n,v); }
			turn(a,k,n,v);
		}
	}

	/// A loop whose rounds are all done at once. Bit `k` of a word is for the round in which its places are the `k`th ones from below.
	private void atOnce(const Statement[] inner,const Family[] order,long rounds){
		static ulong spread(long n,long step){ ulong m=0; foreach(k;0..n) m|=1UL<<k*step; return m; }
		put("{");
		foreach(p,ref s;inner) foreach(k,q;s.places[0..$-1]){
			const w=q.over(rounds), x=spot(w), step=abs(q.step);
			put("const c%s_%s=%s;",p,k,x.part<0?"~0UL":!step?format("-%s",bits(x,0,1)):step==1?bits(x,0,rounds)
				:format("gather(%s,0x%xUL)",bits(x,0,w.len),spread(rounds,step)));
		}
		foreach(ref g;order){
			const p=g.statement, s=&inner[p];
			string[] terms;
			string own;
			foreach(k,list;g.seen){
				auto v=format("c%s_%s",p,k);
				foreach(x;list) v~=x.off<0?format("^d%s<<%s",x.by,-x.off):x.off?format("^d%s>>%s",x.by,x.off):format("^d%s",x.by);
				v=s.ones>>k&1?format("(%s)",v):format("~(%s)",v);
				if(k==g.own) own=v; else terms~=v;
			}
			const t=(terms~mask(rounds)).join("&");
			if(own.length) put("const d%s=%s(%s,%s);",p,g.ownOff<0?"chain":"chainDown",t,own); else put("const d%s=%s;",p,t);
		}
		foreach(p,ref s;inner){
			const q=s.places[$-1], w=q.over(rounds), x=spot(w), step=abs(q.step);
			if(!step){ turn(x,0,1,format("parity(d%s)",p)); continue; }
			if(step>1) put("const e%s=scatter(d%s,0x%xUL);",p,p,spread(rounds,step));
			turnAll([x],(done,n)=>cut(text(step>1?"e":"d",p),done,n,w.len));
		}
		put("}");
	}

	// -- calls ------------------------------------------------------------------------------

	private void call(const ref Statement s){
		const c=&layout.program.subroutines[s.callee], other=&layout.shapes[s.callee];
		string on;
		if(c.controlled){ const x=spot(s.argument(0)[0]); if(x.part>=0) on=bits(x,0,1); }
		put(on.length?format("if(%s){",on):"{");
		scope(success) put("}");
		if(other.isLook){ look(s,layout.looks[s.callee]); return; }
		if(!other.isCompiled){ enter(s,*c); return; }
		auto after=appender!string;
		string[] given;
		Spot[] inTable;
		foreach(ref p;other.parts) if(!p.isOwn){
			auto places=spots(slice(s.argument(p.reg),p.at,p.len));
			if(p.slot>=0){ enforce(places.length==1,"a part in several pieces for "~c.name); inTable~=places; }
			else given~=p.isValue?value(p,places,after):place(p,places);
		}
		if(inTable.length) given=table(inTable)~given;
		if(other.needsFrame) given~=format("frame+%s",shape.frame);
		put("n%s(%-(%s,%));",s.callee,given);
		if(tops.length) put("top=%s;",tops[0]);
		tops=null;
		to~=after[];
	}
	/// A table with the first qubits of these places.
	private string table(Spot[] given){
		const v=names++;
		// If they are all from the table that this subroutine has been given, that is where they are looked up.
		const isOwn=given.all!(q=>q.part>=0&&shape.parts[q.part].slot>=0);
		int[] from;
		string[] pieces;
		foreach(q;given) pieces~=format("Piece(0,%s,%s,%s)",q.at,q.step,isOwn?shape.parts[q.part].slot:numberIn(from,q.part));
		put("static immutable Piece[%s] l%s=[%-(%s,%)];",given.length,v,pieces);
		if(!isOwn) put("const long[%s] f%s=[%-(%s,%)];",from.length,v,from.map!(k=>base(k)));
		put("long[%s] v%s=void;",given.length,v);
		put("first(v%s.ptr,l%s.ptr,%s,%s,%s);",v,v,given.length,isOwn?"slots":format("f%s.ptr",v),isInLoop?"i":"0");
		return format("v%s.ptr",v);
	}
	private static size_t numberIn(ref int[] list,int x){
		const k=list.countUntil(x);
		if(k>=0) return k;
		list~=x;
		return list.length-1;
	}

	/// What to give for a part in variables. `after` gets what there is to do with what comes back.
	private string value(const ref Part p,Spot[] given,ref typeof(appender!string()) after){
		const isOne=given.length==1;
		// The same variables, if they are in just such ones.
		if(isOne&&given[0].part>=0&&!given[0].step&&!given[0].at){
			const mine=&shape.parts[given[0].part];
			if(mine.isValue&&mine.len==p.len) return text("p",given[0].part);
		}
		if(p.isWord&&!p.isOut) return bits(given,0,p.len);
		const v=names++;
		put("%s v%s=0;",typeOf(p),v);
		// What has to be looked up is looked up once.
		const isOnce=isOne&&isFar(given[0])&&p.isIn&&p.isOut;
		if(isOnce) put("long[%s] q%s;",(p.len+63)/64,v);
		for(long k=0;k<p.len&&p.isIn;k+=64){
			const n=min(64,p.len-k), part=p.isWord?"":format("[%s]",k/64);
			if(!isOnce){ put("v%s%s=%s;",v,part,bits(given,k,n)); continue; }
			const q=given[0], at=sum(q,k);
			put("v%s%s=getAt(%s,%s,%s,q%s[%s]);",v,part,nameOf(q),at,n,v,k/64);
			after~=format("\tflipAt(%s,%s,%s,v%s%s^o%s%s,q%s[%s]);\n",nameOf(q),at,n,v,part,v,part,v,k/64);
		}
		if(p.isOut&&p.isIn) put("const o%s=v%s;",v,v);
		if(!p.isOut||isOnce) return text("v",v);
		// What has changed is added to where it came from.
		auto mine=to;
		to=appender!string;
		turnAll(given,(done,n){
			const x=cutOf(text("v",v),done,n,p.len);
			return p.isIn?format("(%s^%s)",x,cutOf(text("o",v),done,n,p.len)):x;
		});
		after~=to[];
		to=mine;
		return text("v",v);
	}

	/// What to give for a part of which the callee only has the place.
	private string place(const ref Part p,Spot[] given){
		if(given.length==1){
			const q=given[0];
			if(p.isWhole){ enforce(!isValue(q)||q.part<0,"qubits in variables for "~f.name); return placeOf(q); }
			if(isFar(q)&&!q.at&&!q.step&&shape.parts[q.part].len==q.len) return text("p",q.part);
			const v=name;
			put("const %s=%s;",v,refTo(q));
			return "&"~v;
		}
		enforce(!p.isWhole,"a part in several pieces from "~f.name);
		return composed(given);
	}

	/// A register made of several pieces. If it is used only `once`, nothing is done beforehand to make that quicker.
	private string composed(Spot[] given,bool once=false){
		const v=names++;
		const isConstant=!given.any!(q=>isFar(q));
		if(!isConstant&&given.length<=6&&!once){
			// A list that is made now, so that what goes on from call to call does not go through a list in each of them.
			put("auto t%s=top;",v);
			put("Ref v%s;",v);
			put("begin(v%s);",v);
			put("{ long n=0;");
			foreach(q;given) put("{ const x=%s; append(v%s,n,&x,0,%s); }",refTo(q),v,q.len);
			put("}");
			put("finish(v%s);",v);
			tops~=text("t",v);
			return text("&v",v);
		}
		int[] from;
		string[] pieces;
		long start=0;
		foreach(q;given){ pieces~=format("Piece(%s,%s,%s,%s)",start,q.at-start,q.step,numberIn(from,q.part)); start+=q.len; }
		// As much as possible from the first one on that comes in groups of the same length.
		int per=0, rest=0;
		long unit=0;
		foreach(n;1..9){
			const length=given[0..min(n,$)].map!(q=>q.len).sum;
			if(given.length<2*n||length<2) continue;
			int k=n;
			while(k<given.length&&given[k].len==given[k-n].len) k++;
			k-=k%n;
			if(k>=2*n&&k>rest){ per=n; rest=k; unit=length; }
		}
		put("static immutable Listed!%s l%s={List(%s,%s,%s,%sUL,%s),[%-(%s,%)]};",pieces.length,v,pieces.length,per,rest<given.length?rest:0,
			unit?ulong.max/unit+1:0,rest/max(per,1)*unit,pieces);
		if(isConstant) put("const long[%s] f%s=[%-(%s,%)];",from.length,v,from.map!(k=>base(k)));
		else{
			string[] registers;
			foreach(j,k;from){
				const isOnePiece=k<0||shape.parts[k].isWhole;
				if(isOnePiece) put("const f%s_%s=Ref(%s);",v,j,base(k));
				registers~=isOnePiece?format("&f%s_%s",v,j):text("p",k);
			}
			put("const(Ref)*[%s] f%s=[%-(%s,%)];",from.length,v,registers);
		}
		put("const v%s=Ref(0,&l%s.list,%sf%s.ptr%s,%s);",v,v,isConstant?"":"null,",v,isConstant?",null":"",isInLoop?"i":"0");
		return text("&v",v);
	}

	/// What a call comes to that looks for an item.
	private void look(const ref Statement s,const ref Look look){
		const width=look.first.len, numbers=look.index.length<62?1L<<look.index.length:long.max;
		put("long row=%s;",look.index.length?bits(spots(indexIn(s,look)),0,min(62,look.index.length)):"0");
		if(look.beyond) put("if(row>=%s) row=beyond%s[row-%s];",look.count,s.callee,look.count);
		if(look.count<numbers){ if(look.beyond) put("if(row>=0){"); else put("if(row<%s){",look.count); }
		scope(success){
			if(tops.length) put("top=%s;",tops[0]);
			tops=null;
			if(look.count<numbers) put("}");
		}
		auto target=spots(slice(s.argument(look.target.reg),look.target.at,width));
		if(look.table>=0){
			turnAll(target,(done,n)=>format("wordOf(tables[%s],%s+%s,%s)",look.table,look.first.at+done,placeIn(look.away),n),long.max);
			return;
		}
		const item=itemOf(s,look);
		if(!look.isExchange){ turnAll(target,(done,n)=>bits(item,done,n),long.max); return; }
		long done=0;
		foreach(q;target) for(long k=0;k<q.len;){
			const n=within(q,k,within(item,done,q.len-k)), v=name;
			if(isFar(item)) put("const %s=trade(%s,%s,%s,%s);",v,nameOf(item),sum(item,done),n,bits(q,k,n));
			else{ put("const %s=%s^%s;",v,bits(item,done,n),bits(q,k,n)); turn(item,done,n,v); }
			turn(q,k,n,v);
			k+=n;
			done+=n;
		}
	}
	/// How far item `row` is from the first one, if it is so much further for each bit.
	private static string placeIn(const long[] away){
		string[] terms;
		for(size_t k=0,end;k<away.length;k=end){
			for(end=k+1;end<away.length&&away[end]==away[k]<<end-k;) end++;
			if(away[k]) terms~=end<away.length?format("(row>>%s&%s)*%s",k,mask(end-k),away[k]):k?format("(row>>%s)*%s",k,away[k]):format("row*%s",away[k]);
		}
		return terms.length?terms.join("+"):"0";
	}
	/// Where item `row` is.
	private Spot itemOf(const ref Statement s,const ref Look look){
		const width=look.first.len;
		auto argument=s.argument(look.first.reg);
		// In one part, which ends after the last item that there is.
		auto all=spots(itemsIn(s,look));
		if(all.length==1) return Spot(all[0].part,all[0].at,width,all[0].step,placeIn(look.away));
		if(all.all!(q=>q.part==all[0].part)&&areApart(s,look)){
			// In pieces that are in one part: how far away they are there.
			auto at=iota(look.count).map!(k=>spot(slice(argument,look.placeOf(k),width)[0]).at).array;
			auto away=look.away.dup;
			foreach(k,ref x;away) x=1L<<k<look.count?at[1L<<k]-at[0]:0;
			Look here={away: away,first: Place(at[0],width)};
			if(iota(look.count).all!(k=>here.placeOf(k)==at[k])) return Spot(all[0].part,at[0],width,all[0].step,placeIn(away));
			const v=name;
			put("static immutable int[%s] %s=[%-(%s,%)];",at.length,v,at);
			return Spot(all[0].part,0,width,all[0].step,v~"[row]");
		}
		// As a register that is put together.
		enforce(!all.any!(q=>isValue(q)),"items in variables and elsewhere for "~f.name);
		return Spot(-2,0,width,0,placeIn(look.away),composed(all,true));
	}

	/// Call one that is not compiled: what is in variables has to be among the qubits for that.
	private void enter(const ref Statement s,const ref Subroutine c){
		put("auto before=top;");
		put("const old=free;");
		put("free=frame+%s;",shape.frame);
		auto back=appender!string;
		void take(string name,long n){ put("const %s=Ref(free);",name); put("free+=%s;",(n+63)/64*64); }
		foreach(k;0..c.sizes.length){
			if(k==c.temporary){ take(text("r",k),c.sizes[k]); continue; }
			string[] from, pieces;
			long start=0;
			foreach(q;spots(s.argument(k))){
				pieces~=format("Piece(%s,%s,%s,%s)",start,(isValue(q)&&q.part>=0?0:q.at)-start,isValue(q)?0:q.step,from.length);
				start+=q.len;
				if(isFar(q)){ from~=text("p",q.part); continue; }
				const v=name;
				from~="&"~v;
				if(q.part<0||!isValue(q)){ put("const %s=Ref(%s);",v,base(q.part)); continue; }
				take(v,q.len);
				for(long j=0;j<q.len;j+=64) put("turn(%s.base+%s,64,%s);",v,j,bits([q],j,min(64,q.len-j)));
				auto mine=to;
				to=appender!string;
				if(c.effects[k]!=Effect.reads) turnAll([q],(done,n)=>format("(load(%s.base+%s,%s)^%s)",v,done,n,bits([q],done,n)));
				put("clearAll(%s.base,%s);",v,q.len);
				back~=to[];
				to=mine;
			}
			put("static immutable Piece[%s] l%s=[%-(%s,%)];",pieces.length,k,pieces);
			put("const(Ref)*[%s] f%s=[%-(%s,%)];",from.length,k,from);
			put("Ref r%s;",k);
			put("compose(r%s,l%s.ptr,%s,%s,f%s.ptr,%s);",k,k,pieces.length,start,k,isInLoop?"i":"0");
		}
		put("const(Ref)*[%s] g=[%-(%s,%)];",c.sizes.length,c.sizes.length.iotaText(k=>text("&r",k)));
		put("enter(%s,g.ptr);",s.callee);
		to~=back[];
		put("top=before;");
		put("free=old;");
	}
}

/// A text for each number below `n`.
string[] iotaText(size_t n,scope string delegate(size_t) each){
	string[] to;
	foreach(k;0..n) to~=each(k);
	return to;
}

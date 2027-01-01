// SPDX-License-Identifier: GPL-2.0-or-later
//
// What interpreted and compiled subroutines do with qubits.
//
// The program runs on one basis state, which has a bit for each qubit, 64 to a word. The words are at a fixed address, so that compiled code
// has it as a constant. What a parameter is, is a `Ref`: the number of its first qubit if it is in one piece, and otherwise a list of pieces.
// Where the list is the same in every call, it is a constant, whose pieces are relative to registers of the caller.
module circuit.qubits;

import core.stdc.stdlib: realloc;

enum ulong* bits=cast(ulong*)0x1000_0000_0000;
/// For each page of 2^page qubits whether there may be a 1 in it.
enum ubyte* touched=cast(ubyte*)0x1800_0000_0000;
enum page=12;
private enum words=page-6; // the same for words

/// From its qubit `start` on, a register is qubit `start+shift` and so on of register `reg` of the frame. In round `i` of a loop, `step*i` comes to
/// that.
struct Piece{ long start, shift; int step, reg; }
/// What a register is made of, before its pieces. The first `covered` qubits are in groups of `per` pieces, and each group has as many qubits:
/// `inverse` is 2^64 divided by that and rounded up. Piece `rest` is the first one after them.
struct List{
	int count, per, rest;
	ulong inverse;
	long covered;
}
struct Listed(int n){ List list; Piece[n] pieces; }
struct Ref{
	long base; // what is added to the number of a qubit before anything else
	const(List)* list; // none: the number is that of the qubit in the program now
	const(long)* frame; // where the registers are that the pieces are from
	const(const(Ref)*)* others; // instead of `frame`: registers that may have pieces themselves. With neither, they are places in the program.
	long round;
}
/// Where lists go that are not constant.
__gshared ubyte* top;

/// What compiled code is given when it is loaded.
struct Given{
	extern(C) void function(int number,const(const(Ref)*)* given) nothrow @nogc enter; // runs a subroutine that is not compiled
	const(const(ulong)*)* tables;
	ubyte* top; // room for lists
	long one; // a qubit that is |1⟩
	long free; // the first one of those after it, which are |0⟩, and for whoever is being called
}

/// Subroutines that run now and then only are compiled quickly. For that, they call all of this, and do not have it in their code.
version(Rare) private enum isPart=false; else private enum isPart=true;

nothrow @nogc:

/// The upper half of a product.
private pragma(LDC_inline_ir) R inlineIR(string s,R,P...)(P);
private alias mulHigh=inlineIR!(`%a = zext i64 %0 to i128
	%b = zext i64 %1 to i128
	%c = mul i128 %a, %b
	%d = lshr i128 %c, 64
	%e = trunc i128 %d to i64
	ret i64 %e`,ulong,ulong,ulong);

/// Where qubit `at` of a register is. `left` gets smaller if there are fewer than that from there on in one piece.
long far(const(Ref)* r,long at,ref long left){
	at+=r.base;
	while(r.list!is null){
		const list=r.list;
		const pieces=cast(const(Piece)*)(list+1);
		int k=list.rest;
		if(at<list.covered) k=cast(int)mulHigh(at,list.inverse)*list.per;
		else for(int b=list.count;b-k>1;){ const m=(k+b)>>1; if(pieces[m].start<=at) k=m; else b=m; }
		while(k+1<list.count&&pieces[k+1].start<=at) k++;
		const p=&pieces[k];
		if(k+1<list.count&&p[1].start-at<left) left=p[1].start-at;
		at+=p.shift+p.step*r.round;
		if(r.frame!is null) return at+r.frame[p.reg];
		if(r.others is null) return at;
		r=r.others[p.reg];
		at+=r.base;
	}
	return at;
}

private ulong mask(int n){ pragma(inline,true); return ~0UL>>(64-n); }

// -- up to 64 qubits ---------------------------------------------------------------------

pragma(inline,isPart){
	ulong load(long q,int n){
		const s=cast(int)(q&63);
		const w=&bits[q>>6];
		return (w[0]>>s|(w[1]<<1)<<(63-s))&mask(n);
	}
	ulong bit(long q){ return bits[q>>6]>>(q&63)&1; }
	/// Negate those of `n` qubits for which `v` has a 1.
	void turn(long q,int n,ulong v){
		const s=cast(int)(q&63);
		auto w=&bits[q>>6];
		w[0]^=v<<s;
		touched[q>>page]=1;
		if(s+n>64){ w[1]^=(v>>1)>>(63-s); touched[(q+n-1)>>page]=1; }
	}
	void turnBit(long q,ulong v){ bits[q>>6]^=v<<(q&63); touched[q>>page]=1; }
	/// Set `n` qubits to 0.
	void wipe(long q,int n){
		const s=cast(int)(q&63), m=mask(n);
		auto w=&bits[q>>6];
		w[0]&=~(m<<s);
		if(s+n>64) w[1]&=~((m>>1)>>(63-s));
	}

	ulong get(const(Ref)* r,long at,int n){ return r.list is null?load(r.base+at,n):getFar(r,at,n); }
	void flip(const(Ref)* r,long at,int n,ulong v){ if(r.list is null) turn(r.base+at,n,v); else flipFar(r,at,n,v); }
	/// `n` qubits of `r` from `at` on, as a register of their own.
	Ref part(const(Ref)* r,long at,long n){ return r.list is null?Ref(r.base+at):partFar(r,at,n); }
}

Ref partFar(const(Ref)* r,long at,long n){
	long left=n;
	const q=far(r,at,left);
	if(left>=n) return Ref(q);
	Ref x=*r;
	x.base+=at;
	return x;
}
ulong getFar(const(Ref)* r,long at,int n){
	ulong v=0;
	for(int s=0;s<n;){
		long left=n-s;
		const q=far(r,at+s,left);
		v|=load(q,cast(int)left)<<s;
		s+=left;
	}
	return v;
}
void flipFar(const(Ref)* r,long at,int n,ulong v){
	for(int s=0;s<n;){
		long left=n-s;
		const q=far(r,at+s,left), x=v>>s&mask(cast(int)left);
		if(x) turn(q,cast(int)left,x);
		s+=left;
	}
}
/// The same as `get`, and where that is, or -1 if it is in several pieces. With that, `flipAt` can do without looking it up.
ulong getAt(const(Ref)* r,long at,int n,ref long q){
	long left=n;
	q=far(r,at,left);
	if(left>=n) return load(q,n);
	q=-1;
	return getFar(r,at,n);
}
void flipAt(const(Ref)* r,long at,int n,ulong v,long q){ if(q>=0) turn(q,n,v); else flipFar(r,at,n,v); }
/// Put `v` there, and say in which bits what was there is different.
ulong trade(const(Ref)* r,long at,int n,ulong v){
	long q;
	v^=getAt(r,at,n,q);
	flipAt(r,at,n,v,q);
	return v;
}

// -- registers of pieces -------------------------------------------------------------------

/// What there is to do before `append` and after the last one.
void begin(ref Ref to){
	to=Ref(0,cast(List*)top);
	*cast(List*)top=List.init;
	top+=List.sizeof;
}
void finish(ref Ref to){ if(to.list.count==1){ to.base=(cast(const(Piece)*)(to.list+1)).shift; to.list=null; } }
/// Add `n` qubits of `r` from `at` on to a register whose pieces are the last ones at `top`. `length` is how many it has.
void append(ref Ref to,ref long length,const(Ref)* r,long at,long n){
	auto list=cast(List*)to.list;
	for(const end=at+n;at<end;){
		long left=end-at;
		const q=far(r,at,left);
		auto p=cast(Piece*)top;
		if(!list.count||p[-1].shift+length!=q){ *p=Piece(length,q-length); top+=Piece.sizeof; list.count++; }
		length+=left;
		at+=left;
	}
}
/// Put a register together of `n` pieces, which are from these registers and have `length` qubits together.
void compose(ref Ref to,const(Piece)* pieces,int n,long length,const(const(Ref)*)* from,long round){
	begin(to);
	long done=0;
	foreach(k;0..n){
		const p=&pieces[k];
		append(to,done,from[p.reg],p.start+p.shift+p.step*round,(k+1<n?p[1].start:length)-p.start);
	}
	finish(to);
}
/// Where the pieces of a list begin that are from these registers, each by itself.
void first(long* to,const(Piece)* pieces,int n,const(long)* frame,long round){
	foreach(k;0..n) to[k]=frame[pieces[k].reg]+pieces[k].shift+pieces[k].step*round;
}
/// The same for so many qubits (`shift`) from some on (`start`) of parameters. It is false if one of them is not in one piece.
bool firstOf(long* to,const(Piece)* pieces,int n,const(const(Ref)*)* from){
	foreach(k;0..n){
		const x=part(from[pieces[k].reg],pieces[k].start,pieces[k].shift);
		if(x.list!is null) return false;
		to[k]=x.base;
	}
	return true;
}

// -- many qubits ----------------------------------------------------------------------------

/// The first page from `k` on that may have a 1 in it, or `end`.
private long nextTouched(long k,long end){
	for(;k<end&&(k&7);k++) if(touched[k]) return k;
	while(k+8<=end&&!*cast(const(ulong)*)&touched[k]) k+=8;
	while(k<end&&!touched[k]) k++;
	return k;
}
/// Call `each` with the words from `first` to `last`, those included, that are in pages that may have a 1 in them, page by page.
private void overPages(alias each)(long first,long last){
	for(long k=first>>words,end=(last>>words)+1;(k=nextTouched(k,end))<end;k++){
		const a=k<<words, b=((k+1)<<words)-1;
		each(k,a>first?a:first,b<last?b:last);
	}
}
void clearAll(long q,long n){
	if(n<=0) return;
	const first=q>>6, last=(q+n-1)>>6, low=~0UL<<(q&63), high=~0UL>>(63-((q+n-1)&63));
	overPages!((k,a,b){
		if(b+1-a==1L<<words&&(a!=first||low==~0UL)&&(b!=last||high==~0UL)){ bits[a..b+1]=0; touched[k]=0; return; }
		foreach(w;a..b+1) bits[w]&=~((w==first?low:~0UL)&(w==last?high:~0UL));
	})(first,last);
}
bool isZeroAll(long q,long n){
	if(n<=0) return true;
	const first=q>>6, last=(q+n-1)>>6, low=~0UL<<(q&63), high=~0UL>>(63-((q+n-1)&63));
	ulong any=0;
	overPages!((k,a,b){ foreach(w;a..b+1) any|=bits[w]&(w==first?low:~0UL)&(w==last?high:~0UL); })(first,last);
	return !any;
}
void clear(const(Ref)* r,long at,long n){ while(n>0){ long left=n; clearAll(far(r,at,left),left); at+=left; n-=left; } }
bool isZero(const(Ref)* r,long at,long n){
	while(n>0){ long left=n; if(!isZeroAll(far(r,at,left),left)) return false; at+=left; n-=left; }
	return true;
}

/// What some qubits hold, to be put back there or somewhere else. Of pages without a 1 in them, this says nothing.
struct Saved{
	ulong* data;
	size_t length, room;
nothrow @nogc:
	private void grow(size_t more){
		if(length+more<=room) return;
		room=2*(length+more)+64;
		data=cast(ulong*)realloc(data,room*8);
	}
	/// Add what `n` qubits of `r` from `at` on hold: how many pieces there are, and for each where it starts, how many qubits it has, and these.
	void keep(const(Ref)* r,long at,long n){
		grow(1);
		const count=length++;
		data[count]=0;
		for(long done=0;done<n;){
			long left=n-done;
			const q=far(r,at+done,left), end=q+left;
			for(long k=q>>page,last=((end-1)>>page)+1;(k=nextTouched(k,last))<last;k++){
				const a=k<<page>q?k<<page:q, b=(k+1)<<page<end?(k+1)<<page:end;
				grow(2+(b-a+63)/64);
				data[count]++;
				data[length++]=done+a-q;
				data[length++]=b-a;
				for(long x=a;x<b;x+=64) data[length++]=load(x,b-x<64?cast(int)(b-x):64);
			}
			done+=left;
		}
	}
	/// The same again, in the same order, after `length` has been set to 0, puts it back.
	void putBack(const(Ref)* r,long at,long n){
		clear(r,at,n);
		foreach(_;0..data[length++]){
			long start=at+data[length++], m=data[length++];
			for(;m>0;start+=64,m-=64){ const v=data[length++]; if(v) flip(r,start,m<64?cast(int)m:64,v); }
		}
	}
	void keep(long q,long n){ const r=Ref(q); keep(&r,0,n); }
	void putBack(long q,long n){ const r=Ref(q); putBack(&r,0,n); }
}
/// How many words there would be to keep.
long wordsIn(const(Ref)* r,long at,long n){
	long all=0;
	while(n>0){
		long left=n;
		const q=far(r,at,left);
		overPages!((k,a,b){ all+=b+1-a; })(q>>6,(q+left-1)>>6);
		all+=2;
		at+=left;
		n-=left;
	}
	return all;
}

/// A number that is another one if these qubits hold something else, most certainly.
ulong signOf(const(Ref)* r,long at,long n){
	ulong sign=0;
	for(long done=0;done<n;){
		long left=n-done;
		const q=far(r,at+done,left), end=q+left;
		for(long k=q>>page,last=((end-1)>>page)+1;(k=nextTouched(k,last))<last;k++){
			const a=k<<page>q?k<<page:q, b=(k+1)<<page<end?(k+1)<<page:end;
			for(long x=a;x<b;x+=64) if(ulong v=load(x,b-x<64?cast(int)(b-x):64)){
				v=(v^(done+x-q)*0x9e3779b97f4a7c15)*0xbf58476d1ce4e5b9;
				v=(v^v>>29)*0x94d049bb133111eb;
				sign+=v^v>>32;
			}
		}
		done+=left;
	}
	return sign;
}

/// A condition on several qubits at once: those of a register from `at` on are to be 1, or 0.
struct Wide{ const(Ref)* r; long at; bool one; }

/// Negate `n` qubits from `at` on where all of `wide` say so.
void flipWide(const(Ref)* r,long at,long n,const(Wide)* wide,int count){
	for(long k=0;k<n;){
		// As far as all of them are in one piece each.
		long left=n-k, q=far(r,at+k,left);
		long[8] from=void;
		foreach(j;0..count) from[j]=far(wide[j].r,wide[j].at+k,left);
		k+=left;
		while(left>0){
			const m=left<64?cast(int)left:64;
			ulong v=mask(m);
			foreach(j;0..count){ const x=load(from[j],m); v&=wide[j].one?x:~x; from[j]+=m; }
			if(v) turn(q,m,v);
			q+=m;
			left-=m;
		}
	}
}
/// Exchange `n` qubits of two registers, those for which all of `wide` say so.
void swapWide(const(Ref)* a,long x,const(Ref)* b,long y,long n,const(Wide)* wide,int count){
	for(long k=0;k<n;){
		long left=n-k, p=far(a,x+k,left), q=far(b,y+k,left);
		long[8] from=void;
		foreach(j;0..count) from[j]=far(wide[j].r,wide[j].at+k,left);
		k+=left;
		while(left>0){
			const m=left<64?cast(int)left:64;
			ulong v=load(p,m)^load(q,m);
			foreach(j;0..count){ const z=load(from[j],m); v&=wide[j].one?z:~z; from[j]+=m; }
			if(v){ turn(p,m,v); turn(q,m,v); }
			p+=m;
			q+=m;
			left-=m;
		}
	}
}

// -- words ------------------------------------------------------------------------------------

/// `n` bits from bit `at` on of words that go on for one more, and how to negate some of them.
pragma(inline,isPart) ulong wordOf(const(ulong)* w,long at,int n){
	const s=cast(int)(at&63);
	return (w[at>>6]>>s|(w[(at>>6)+1]<<1)<<(63-s))&mask(n);
}
pragma(inline,isPart) void turnWord(ulong* w,long at,int n,ulong v){
	const s=cast(int)(at&63);
	w[at>>6]^=v<<s;
	if(s+n>64) w[(at>>6)+1]^=(v>>1)>>(63-s);
}

/// What a loop over ands comes to that hands something from bit to bit: `d[i]=p[i]&(v[i]^d[i-1])`, or the same from the last one on.
pragma(inline,isPart) ulong chain(ulong p,ulong v){
	ulong d=p&v;
	static foreach(s;[1,2,4,8,16,32]){ d^=p&d<<s; p&=p<<s; }
	return d;
}
pragma(inline,isPart) ulong chainDown(ulong p,ulong v){
	ulong d=p&v;
	static foreach(s;[1,2,4,8,16,32]){ d^=p&d>>s; p&=p>>s; }
	return d;
}

/// The bits of `v` where `mask` has a 1, one after the other, and back.
ulong gather(ulong v,ulong mask){
	static if(__traits(targetHasFeature,"bmi2")) return pext(v,mask);
	else{ ulong to=0; for(int k=0;mask;k++,mask&=mask-1) if(v&(mask&-mask)) to|=1UL<<k; return to; }
}
ulong scatter(ulong v,ulong mask){
	static if(__traits(targetHasFeature,"bmi2")) return pdep(v,mask);
	else{ ulong to=0; for(int k=0;mask;k++,mask&=mask-1) if(v>>k&1) to|=mask&-mask; return to; }
}
static if(__traits(targetHasFeature,"bmi2")){
	private pragma(LDC_intrinsic,"llvm.x86.bmi.pext.64") ulong pext(ulong,ulong) pure @safe;
	private pragma(LDC_intrinsic,"llvm.x86.bmi.pdep.64") ulong pdep(ulong,ulong) pure @safe;
}
/// Whether there is an odd number of them.
ulong parity(ulong v){
	static foreach(s;[32,16,8,4,2,1]) v^=v>>s;
	return v&1;
}

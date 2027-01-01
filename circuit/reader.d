// SPDX-License-Identifier: GPL-2.0-or-later
//
// Reads OpenQASM as `hqir --qasm --experimental-loops` writes it, if all gates are X and swaps under conditions.
//
// Some of what the simulator knows about a program is only in the names that hqir gives:
//
// - if the first parameter is the single qubit `c`, a subroutine does nothing where that is |0⟩,
// - `t` is |0⟩ before a call and after it, and `f`, for results, before one that does something,
// - `f_inv` undoes `f`, and has `f` |0⟩ after it instead.
//
// The interpreter looks at `f` and, where that is not clear, at `t`. A plain program does all that the circuit does, even what it undoes, but for
// calls whose `c` is |0⟩, and it does a few of these for each subroutine to see that they change nothing. What adds an item of a constant table to
// `f`, for which all items come by one after the other, is known by its form in any case.
module circuit.reader;

import circuit.program;
import circuit.undone: Body;
import std.algorithm: canFind, countUntil, endsWith, min;
import std.array: appender;
import std.conv: text;
import std.mmfile: MmFile;

/// Reads a program. What cannot be run is an exception.
Program readProgram(string file,bool isPlain=false){ return (new Reader(file,isPlain)).program; }

private final class Reader{
	Program program;
	private const(char)* p, e, start;
	private int[string] byName, tableByName;
	private string[] names; // of the parameters of the subroutine that is being read
	private long[] sizes;
	private Place[][string] aliases;
	private long begin, turn=1; // of the loop that is being read: its first round, and 1 or -1
	private bool isPlain;

	this(string file,bool isPlain){
		this.isPlain=program.isPlain=isPlain;
		scope mapped=new MmFile(file);
		const everything=cast(const(char)[])mapped[];
		start=p=everything.ptr;
		e=p+everything.length;
		read();
	}

	// -- words ---------------------------------------------------------------------------

	private noreturn fail(string what){
		long line=1;
		foreach(each;start[0..p-start]) line+=each=='\n';
		throw new Exception(text("line ",line,": ",what));
	}
	private void space(){
		while(p<e){
			if(*p==' '||*p=='\t'||*p=='\r'||*p=='\n') p++;
			else if(*p=='/'&&p+1<e&&p[1]=='/'){ while(p<e&&*p!='\n') p++; }
			else break;
		}
	}
	private bool at(string s){ space(); return p+s.length<=e&&p[0..s.length]==s; }
	private bool take(string s){ if(!at(s)) return false; p+=s.length; return true; }
	private void need(string s){ if(!take(s)) fail(text("expected ",s," at ",p[0..min(40,e-p)])); }
	private const(char)[] word(){
		space();
		const from=p;
		while(p<e&&(*p>='a'&&*p<='z'||*p>='A'&&*p<='Z'||*p>='0'&&*p<='9'||*p=='_')) p++;
		return from[0..p-from];
	}
	private long number(){
		space();
		const isNegative=p<e&&*p=='-';
		if(isNegative) p++;
		const from=p;
		long v=0;
		while(p<e&&*p>='0'&&*p<='9') v=v*10+(*p++-'0');
		if(p==from) fail("expected a number");
		return isNegative?-v:v;
	}
	/// `at`, `at + i`, `at + step * i` or `at - step * i`.
	private void index(out long at,out long step){
		at=number();
		if(take("+")){
			if(take("i")){ step=1; return; }
			step=number();
		}else if(take("-")) step=-number();
		else return;
		need("*");
		need("i");
	}

	// -- statements ------------------------------------------------------------------------

	private void operand(ref Place[] to){
		const w=word();
		if(auto alias_=w in aliases){ to~=*alias_; return; }
		const r=names.countUntil(w);
		if(r<0) fail(text("what is ",w,"?"));
		if(!take("[")){ to~=Place(0,sizes[r],0,cast(int)r); return; }
		long from, step, len=1;
		index(from,step);
		if(take(":")){
			long until, other;
			index(until,other);
			if(other!=step) fail("a range that grows from round to round");
			len=until-from+1;
		}
		need("]");
		from+=step*begin;
		step*=turn;
		if(step<int.min||step>int.max) fail("a step that is too large");
		to~=Place(from,len,cast(int)step,cast(int)r);
	}

	/// The gate `w`, after its modifiers.
	private void gate(ref Statement s,const(char)[] w){
		uint more=0;
		switch(w){
			case "x": s.what=What.flip; break;
			case "cx": s.what=What.flip; more=1; break;
			case "ccx": s.what=What.flip; more=2; break;
			case "swap": s.what=What.swap; break;
			case "cswap": s.what=What.swap; more=1; break;
			default: fail(text("no way to run ",w," on a basis state"));
		}
		while(more--) s.ones|=1<<s.controls++;
		do{
			const n=s.places.length;
			operand(s.places);
			if(s.places.length!=n+1) fail("a gate on an alias of several ranges");
		}while(take(","));
		need(";");
		if(s.places.length!=s.controls+(s.what==What.flip?1:2)) fail("a gate on another number of qubits");
		const len=s.places[$-1].len;
		foreach(k,q;s.places) if(q.len!=len&&(q.len!=1||k>=s.controls)) fail("a gate on ranges of different lengths");
	}

	private void call(ref Statement s,int callee){
		const c=&program.subroutines[callee];
		if(s.controls) fail("a call under a condition");
		s.what=What.call;
		s.callee=callee;
		need("(");
		if(!take(")")){
			do{
				const n=s.places.length;
				operand(s.places);
				s.counts~=cast(uint)(s.places.length-n);
				long given=0;
				foreach(q;s.places[n..$]) given+=q.len;
				if(s.counts.length>c.sizes.length||given!=c.sizes[s.counts.length-1]) fail(text("an argument of another size for ",c.name));
			}while(take(","));
			need(")");
		}
		need(";");
		if(s.counts.length!=c.sizes.length) fail(text("another number of arguments for ",c.name));
	}

	/// All statements up to the end of a subroutine, or of the program.
	private Statement[] block(bool isProgram){
		auto body=appender!(Statement[]);
		string[] inner; // the aliases of the loop that this is in
		bool isOpen=false;
		aliases.clear();
		while(true){
			space();
			if(p>=e){ if(!isProgram||isOpen) fail("the end of the program in a block"); return body[]; }
			Statement s;
			if(take("}")){
				if(!isOpen){ if(isProgram) fail("a } too many"); return body[]; }
				isOpen=false;
				foreach(each;inner) aliases.remove(each);
				inner=null;
				s.what=What.end;
				body~=s;
				begin=0;
				turn=1;
				continue;
			}
			if(take("let ")){
				const w=word().idup;
				need("=");
				Place[] of;
				do operand(of); while(take("++"));
				need(";");
				aliases[w]=of;
				if(isOpen) inner~=w;
				continue;
			}
			if(take("for int i in [")){
				if(isOpen) fail("a loop in a loop");
				isOpen=true;
				s.what=What.loop;
				begin=number();
				need(":");
				auto to=number();
				if(take(":")){ turn=to; to=number(); }
				if(turn!=1&&turn!=-1) fail("a loop with another step");
				s.rounds=(to-begin)*turn+1;
				if(s.rounds<1) fail("a loop without rounds");
				need("]");
				need("{");
				body~=s;
				continue;
			}
			while(true){
				if(take("ctrl @")) s.ones|=1<<s.controls++;
				else if(take("negctrl @")) s.controls++;
				else if(at("ctrl(")||at("negctrl(")){
					const one=word()=="ctrl";
					need("(");
					auto n=number();
					need(")");
					need("@");
					while(n--) s.ones|=one<<s.controls++;
				}else break;
				if(s.controls>7) fail("more than seven controls");
			}
			const w=word();
			if(auto f=w in byName) call(s,*f); else gate(s,w);
			body~=s;
		}
	}

	// -- subroutines -------------------------------------------------------------------------

	private void read(){
		take("OPENQASM 3.0;");
		take("include \"stdgates.inc\";");
		while(true){
			if(take("const bit[")) table();
			else if(take("def ")) subroutine();
			else break;
		}
		Subroutine f={name: "the program"};
		names=null;
		sizes=null;
		if(take("qubit[")){
			program.qubits=number();
			need("]");
			names=[word().idup];
			need(";");
			sizes=[program.qubits];
		}
		f.sizes=sizes;
		finish(f,block(true));
	}

	private void subroutine(){
		Subroutine f={name: word().idup};
		names=null;
		sizes=null;
		need("(");
		if(!take(")")){
			do{
				need("qubit");
				const isRange=take("[");
				sizes~=isRange?number():1;
				if(isRange) need("]");
				names~=word().idup;
				if(names.length==1) f.controlled=names[0]=="c"&&!isRange;
			}while(take(","));
			need(")");
		}
		need("{");
		if(names.length>7) fail("more than seven parameters");
		f.sizes=sizes;
		f.fresh=f.name.endsWith("_inv")?-1:cast(int)names.countUntil("f");
		f.temporary=cast(int)names.countUntil("t");
		const own=cast(int)program.subroutines.length;
		if(isLook(f)){
			f.inverse=own;
			f.effects=new Effect[sizes.length];
			f.effects[f.target]=Effect.adds;
			f.fresh=-1;
			program.subroutines~=f;
		}else{
			if(isPlain) f.fresh=-1;
			if(auto forth=f.name.endsWith("_inv")?f.name[0..$-4] in byName:null){
				f.inverse=*forth;
				program.subroutines[*forth].inverse=own;
			}
			finish(f,block(false));
		}
		byName[f.name]=own;
	}

	private void finish(ref Subroutine f,Statement[] statements){
		auto body=Body(&program,&f);
		auto left=body.leaveOut(statements,isPlain);
		f.code=program.code.length;
		program.subroutines~=f;
		program.add(left);
	}

	/// `const bit[n] d = "...";`, with the last bit first.
	private void table(){
		const n=number();
		need("]");
		const w=word().idup;
		need("=");
		need("\"");
		auto bits=new ulong[n/64+2];
		if(e-p<n) fail("the end of the program in a table");
		foreach(k;0..n) if(p[n-1-k]=='1') bits[k>>6]|=1UL<<(k&63);
		p+=n;
		need("\"");
		need(";");
		tableByName[w]=cast(int)program.tables.length;
		program.tables~=Table(bits,n);
	}

	/// Whether what comes now is the body of a look into a table: a loop over its items, with `if (d[...])` for the bits of each.
	private bool isLook(ref Subroutine f){
		if(!p[0..min(600,e-p)].canFind("for int j in")) return false;
		const length=p[0..e-p].countUntil("\n}");
		if(length<0) fail("a subroutine without an end");
		const body=p[0..length], at=body.countUntil("if (");
		if(!body.canFind("for int j in")||at<0) return false;
		const w=body[at+4..$];
		const name=w[0..w.countUntil('[')];
		auto t=name in tableByName;
		if(!t) fail(text("no table ",name));
		f.table=*t;
		p+=length+2;
		return true;
	}
}

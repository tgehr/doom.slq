// SPDX-License-Identifier: GPL-2.0-or-later
//
// A game over a network. One computer is the host, and the others join it. For every step
// of the game each of them sends the input word of its player to the host, and the host
// sends the words of all players to everybody. Nobody takes a step before all words for it
// are there, so all computers go through the same states, and no state is ever sent.
//
// A word is for a step that comes a little later, so that it has the time to get around.
// Messages can get lost, come twice or in another order. So each one has everything that
// is not known to have arrived, and says what has arrived here.
module net;

import std.algorithm, std.array, std.conv, std.exception, std.format, std.range, std.socket, std.string;
import std.bitmanip: littleEndianToNative, nativeToLittleEndian;

enum ushort usualPort=5029; /// The one that Doom has used itself.
enum mostPlayers=4;
/// In an input word (src/player.slq): the player has left, and does not come back.
enum ulong gone=1UL<<53;

/// What the host decides about a game: also the kind of deathmatch or 0, options, and the
/// minutes after which a level of a deathmatch ends, as src/game.slq has them.
struct Rules{ int map, skill, players, delay, deathmatch, options, minutes; }

/// How messages get from one computer to another. Who is there has a number; for those who
/// join, the host has number 0.
interface Wire{
	void send(const(ubyte)[] message,int to);
	/// The next message that has come, or null.
	const(ubyte)[] receive(out int from);
}

private enum Kind: ubyte{
	hello, // to the host: what build of the game this is, a number that tells who it is, the time, and how long an answer takes
	welcome, // the number of the player, how many are still missing, and the time from the hello
	refusal, // why not, or why not any more
	begin, // the rules, and the number of the player
	words, // the words of a player that the host lacks, and what the state was after some step
	sets, // the words of all players that somebody lacks
	leave,
}
private enum magic="Doom in Silq 1"; // with the version of all this
private enum most=32; // steps in one message
private enum pause=15; // ms until something that may be lost is sent again
private enum patience=10_000; // ms until somebody who says nothing is gone

private class BadMessage: Exception{ mixin basicExceptionCtors; }
/// The numbers and texts of a message, one after the other.
private struct Writer{
	ubyte[] data;
	this(Kind kind){ data=cast(ubyte[])magic.dup~cast(ubyte)kind; }
	ref Writer put(T)(T value) return{ data~=nativeToLittleEndian(value)[]; return this; }
	ref Writer put(string text) return{ put(cast(ushort)text.length); data~=text.representation; return this; }
	ref Writer put(Rules rules) return{ foreach(each;rules.tupleof) put(each); return this; }
}
private struct Reader{
	const(ubyte)[] data;
	T get(T)(){
		enforce!BadMessage(data.length>=T.sizeof);
		const ubyte[T.sizeof] bytes=data[0..T.sizeof];
		data=data[T.sizeof..$];
		return littleEndianToNative!T(bytes);
	}
	string text(){
		const length=get!ushort;
		enforce!BadMessage(data.length>=length);
		scope(exit) data=data[length..$];
		return (cast(const(char)[])data[0..length]).idup;
	}
	Rules rules(){
		Rules found;
		foreach(ref each;found.tupleof) each=get!int;
		return found;
	}
}

/// What the game needs of a connection, at the host and at the others.
abstract class Link{
	Rules rules;
	int seat; /// The number of the player here.
	ulong[][] sets; /// For each step so far the words of all players.
	protected Wire wire;
	protected ulong[] own; // for each step, also those that are not complete

	/// The next word of the player here. The first ones are for the steps before they can arrive.
	void put(ulong word){ own~=word; }
	/// Send and receive what there is to send and receive now, which is a time in ms.
	abstract void pump(long now);
	/// This is what the state was after a step, so that the host notices if the games are not the same.
	abstract void check(uint step,uint digest);
	/// The player here is leaving.
	abstract void leave(long now);
	protected void start(){ foreach(i;0..rules.delay) put(0); }

	/// The messages that have come, as far as they make sense.
	protected void read(void delegate(Kind,ref Reader,int) handle){
		int from;
		while(auto message=wire.receive(from)){
			if(!message.startsWith(magic.representation)||message.length==magic.length) continue;
			const kind=message[magic.length];
			auto rest=Reader(message[magic.length+1..$]);
			if(kind<=Kind.max) try handle(cast(Kind)kind,rest,from);
			catch(BadMessage) continue;
		}
	}
	protected void send(Writer message,int to){ wire.send(message.data,to); }
}

/// The one that the others join.
final class Host: Link{
	/// What is to be said about who is there, if anybody wants to hear it.
	void delegate(string) told;
	private void tell(string text){ if(told) told(text); }
	private static struct Guest{
		int peer;
		uint who; // the number that it goes by
		int answer=-1; // ms that a message and its answer take
		int hellos;
		bool left;
		ulong[] words; // for each step
		uint has; // sets that have arrived there
		long heard, told; // when it was heard last, and when something was sent to it
	}
	private Guest*[mostPlayers] guests; // by the numbers of their players
	private string build;
	private uint session;
	private bool begun;
	private uint[uint] digests; // of the game here, by step
	private int wantedDelay;

	/// A game for so many players, of whom the first one is here. Everybody has to have the same
	/// build of the game. Unless there is a number of steps that words wait, that is found out.
	this(Wire wire,string build,Rules rules,uint session){
		this.wire=wire;
		this.build=build;
		this.rules=rules;
		this.session=session;
		wantedDelay=rules.delay;
	}

	/// Whether all players are there, and the game has begun.
	bool ready(long now){
		pump(now);
		if(begun) return true;
		// Some greetings are enough to know how long an answer takes.
		if(iota(1,rules.players).any!(i=>!guests[i]||guests[i].hellos<4)) return false;
		if(!wantedDelay) rules.delay=delayFor(guests[].filter!(each=>each!is null).map!(each=>each.answer).fold!max(0));
		begun=true;
		start();
		foreach(i;1..rules.players) begin(i);
		return true;
	}
	private void begin(int seat){
		send(Writer(Kind.begin).put(session).put(cast(ubyte)seat).put(rules),guests[seat].peer);
	}

	override void pump(long now){
		read((kind,ref message,from){
			switch(kind){
				case Kind.hello: hello(message,from,now); break;
				case Kind.words: words(message,from,now); break;
				case Kind.leave:
					if(message.get!uint==session) if(auto guest=guestAt(from)) guest.left=true;
					break;
				default: break;
			}
		});
		foreach(seat,guest;guests) if(guest&&!guest.left&&now-guest.heard>patience){
			if(begun) guest.left=true;
			else{
				tell(format("player %s has gone again",seat+1));
				guests[seat]=null;
			}
		}
		if(!begun) return;
		const before=sets.length;
		while(true){
			const step=sets.length;
			if(own.length<=step) break;
			auto set=new ulong[rules.players];
			set[0]=own[step];
			bool complete=true;
			foreach(seat;1..rules.players){
				auto guest=guests[seat];
				if(guest.words.length>step) set[seat]=guest.words[step];
				else if(guest.left) set[seat]=gone;
				else complete=false;
			}
			if(!complete) break;
			sets~=set;
		}
		foreach(guest;guests) if(guest&&!guest.left&&(sets.length>before||now-guest.told>=pause&&(guest.has<sets.length||now-guest.told>=10*pause))){
			auto message=Writer(Kind.sets).put(session).put(cast(uint)guest.words.length).put(guest.has);
			foreach(set;sets[guest.has..$].take(most)) foreach(word;set) message.put(word);
			send(message,guest.peer);
			guest.told=now;
		}
	}
	private Guest* guestAt(int peer){
		foreach(guest;guests) if(guest&&guest.peer==peer) return guest;
		return null;
	}

	private void hello(ref Reader message,int from,long now){
		const there=message.text, who=message.get!uint, wanted=message.get!ubyte, time=message.get!uint, answer=message.get!int;
		auto seat=guests[].countUntil!(each=>each&&each.who==who);
		if(seat<0){
			string problem=there!=build?"the host has another build of the game: all have to have the same WAD, the same version, and be built for as many players"
				:begun?"the game has begun without you":null;
			if(!problem){
				bool free(size_t i){ return i>0&&i<rules.players&&!guests[i]; }
				seat=free(wanted)?wanted:iota(0,mostPlayers).countUntil!free;
				if(seat<0) problem="there are enough players";
			}
			if(problem){
				send(Writer(Kind.refusal).put(who).put(problem),from);
				return;
			}
			guests[seat]=new Guest(from,who);
			tell(format("player %s is there, %s",seat+1,missing?format("and %s missing",missing):"and so are all"));
		}
		auto guest=guests[seat];
		guest.peer=from;
		guest.heard=now;
		guest.answer=max(guest.answer,answer);
		if(answer>=0) guest.hellos++;
		if(begun) begin(cast(int)seat);
		else send(Writer(Kind.welcome).put(who).put(cast(ubyte)seat).put(cast(ubyte)missing).put(time),from);
	}
	private int missing(){ return cast(int)iota(1,rules.players).count!(i=>!guests[i]); }

	private void words(ref Reader message,int from,long now){
		if(message.get!uint!=session||!begun) return;
		auto guest=guestAt(from);
		if(!guest||guest.left) return;
		guest.heard=now;
		guest.has=max(guest.has,min(message.get!uint,cast(uint)sets.length));
		const step=message.get!uint, there=message.get!uint;
		if(auto here=step in digests) if(*here!=there){
			// That must not happen, but a compiler can make a mistake.
			tell(format("after step %s the game of player %s is not the same as this one any more, so it goes on without that player",step,guests[].countUntil(guest)+1));
			send(Writer(Kind.refusal).put(guest.who).put(format("after step %s this game is not the same as that of the host any more",step)),from);
			guest.left=true;
			return;
		}
		const first=message.get!uint;
		for(uint at=first;message.data.length>=ulong.sizeof;at++){
			const word=message.get!ulong&~gone;
			if(at==guest.words.length) guest.words~=word;
		}
	}
	override void check(uint step,uint digest){ digests[step]=digest; }

	/// The player of the host leaves, but the others can go on, as long as this relays their words.
	override void leave(long now){ relay(now); }
	void relay(long now){
		const next=guests[].filter!(each=>each&&!each.left).map!(each=>each.words.length).fold!max(0UL);
		while(own.length<next) own~=gone;
		pump(now);
	}
	/// Whether anybody else is still there.
	bool needed(){ return begun&&guests[].any!(each=>each&&!each.left); }
}

/// How many steps a word waits, if a message and its answer take so many ms.
int delayFor(int answer){ return clamp((answer+4)*35/1000+1,1,12); }

/// One of the others.
final class Guest: Link{
	string refusal; /// Why it cannot join, or cannot stay, if so.
	int missing=-1; /// How many are still missing, or -1 if the host has not answered yet.
	private string build;
	private uint who, session;
	private int wanted, answer=-1;
	private bool begun, alone;
	private uint has; // words that have arrived at the host
	private long heard=-1, told=-patience; // the time in ms, which starts with 0
	private uint checkedStep, checkedDigest;

	/// It goes by a number that nobody else should have, and can ask for a certain player.
	this(Wire wire,string build,uint who,int wanted=0){
		this.wire=wire;
		this.build=build;
		this.who=who;
		this.wanted=wanted;
	}
	/// Whether the game has begun.
	bool ready(long now){
		pump(now);
		if(!begun&&now-told>=100){
			send(Writer(Kind.hello).put(build).put(who).put(cast(ubyte)wanted).put(cast(uint)now).put(answer),0);
			told=now;
		}
		return begun;
	}

	/// Whether the host has not been heard for a long time, or has sent the player here away. The
	/// game goes on, but everybody else has left it.
	bool lost(){ return alone; }

	override void pump(long now){
		if(heard<0) heard=now;
		read((kind,ref message,from){
			if(from) return; // not from the host
			switch(kind){
				case Kind.welcome:
					if(message.get!uint!=who) break;
					heard=now;
					seat=message.get!ubyte;
					missing=message.get!ubyte;
					answer=max(answer,cast(int)(cast(uint)now-message.get!uint));
					break;
				case Kind.refusal:
					if(message.get!uint!=who) break;
					refusal=message.text;
					alone=begun;
					break;
				case Kind.begin:
					if(begun) break;
					const game=message.get!uint, place=message.get!ubyte;
					const its=message.rules;
					enforce!BadMessage(place>=1&&place<its.players&&its.players<=mostPlayers&&its.map>=0&&its.skill>=1&&its.skill<=5&&its.delay>=0&&its.delay<=100);
					session=game;
					seat=place;
					rules=its;
					heard=now;
					begun=true;
					start();
					break;
				case Kind.sets:
					if(!begun||message.get!uint!=session) break;
					heard=now;
					has=max(has,min(message.get!uint,cast(uint)own.length));
					const first=message.get!uint;
					for(uint at=first;message.data.length>=rules.players*ulong.sizeof;at++){
						auto set=new ulong[rules.players];
						foreach(ref word;set) word=message.get!ulong;
						if(at==sets.length&&!alone) sets~=set;
					}
					break;
				default: break;
			}
		});
		if(!begun) return;
		if(now-heard>patience) alone=true;
		if(alone){
			while(sets.length<own.length){
				auto set=gone.repeat(rules.players).array;
				set[seat]=own[sets.length];
				sets~=set;
			}
			return;
		}
		if(own.length>sent||now-told>=pause){
			auto message=Writer(Kind.words).put(session).put(cast(uint)sets.length).put(checkedStep).put(checkedDigest).put(has);
			foreach(word;own[has..$].take(most)) message.put(word);
			send(message,0);
			sent=own.length;
			told=now;
		}
	}
	private size_t sent;
	override void check(uint step,uint digest){
		checkedStep=step;
		checkedDigest=digest;
	}
	override void leave(long now){ if(begun&&!alone) foreach(i;0..3) send(Writer(Kind.leave).put(session),0); }
}

/// The wire that goes everywhere.
final class Internet: Wire{
	private UdpSocket socket;
	private Address[] peers;
	private ubyte[2048] buffer;

	/// For the host, who can be reached at this port.
	this(ushort port){
		socket=new UdpSocket(AddressFamily.INET);
		socket.bind(new InternetAddress(InternetAddress.ADDR_ANY,port));
		socket.blocking=false;
	}
	/// For somebody who joins that one: a name or an address, and a port after a colon if it is not the usual one.
	this(string host){
		auto parts=host.findSplit(":");
		auto found=getAddress(parts[0],parts[1].length?parts[2].to!ushort:usualPort).find!(each=>each.addressFamily==AddressFamily.INET);
		enforce(!found.empty,"there is no computer called "~parts[0]);
		peers=[found.front];
		socket=new UdpSocket(AddressFamily.INET);
		socket.bind(new InternetAddress(InternetAddress.ADDR_ANY,InternetAddress.PORT_ANY));
		socket.blocking=false;
	}
	/// Whatever does not go out is lost, as on the way.
	override void send(const(ubyte)[] message,int to){ socket.sendTo(message,peers[to]); }
	override const(ubyte)[] receive(out int from){
		Address address;
		foreach(i;0..64){ // some calls fail because of something that has been sent
			const length=socket.receiveFrom(buffer[],address);
			if(length==Socket.ERROR&&wouldHaveBlocked) return null;
			if(length<=0) continue;
			const name=address.toString;
			auto place=peers.countUntil!(each=>each.toString==name);
			if(place<0){
				if(peers.length>=1000) continue;
				place=peers.length;
				peers~=address;
			}
			from=cast(int)place;
			return buffer[0..length].idup;
		}
		return null;
	}
}

version(unittest) private{
	import std.random: Random, uniform, uniform01;
	/// A bad network in one place: messages take a while, and some get lost or come twice.
	final class Net{
		static struct Message{ const(ubyte)[] data; int from, to; long due; }
		Message[] messages;
		Random chance;
		long now;
		double loss;
		int slowest;
		bool[int] cut; // who cannot be reached
		this(uint seed,double loss,int slowest){ chance=Random(seed); this.loss=loss; this.slowest=slowest; }
		Wire at(int place){
			return new class Wire{
				override void send(const(ubyte)[] message,int to){
					foreach(i;0..chance.uniform01<0.1?2:1){
						if(chance.uniform01<loss||place in cut||to in cut) continue;
						messages~=Message(message.idup,place,to,now+uniform!"[]"(1,slowest,chance));
					}
				}
				override const(ubyte)[] receive(out int from){
					const i=messages.countUntil!(each=>each.to==place&&each.due<=now);
					if(i<0) return null;
					from=messages[i].from;
					scope(exit) messages=messages[0..i]~messages[i+1..$];
					return messages[i].data;
				}
			};
		}
	}
	ulong wordOf(int seat,size_t step){ return (seat+1)*1000+step; }
}
unittest{ // All get the same words for the same steps, however bad the network is.
	foreach(seed,loss,slowest;zip(iota(1,7),[0.0,0.0,0.2,0.4,0.2,0.4],[1,40,10,30,120,80])){
		auto net=new Net(seed,loss,slowest);
		const players=2+seed%3;
		auto host=new Host(net.at(0),"build",Rules(3,4,players,0,2,4,20),77);
		auto guests=iota(1,players).map!(i=>new Guest(net.at(i),"build",100+i)).array;
		while(!host.ready(net.now)){
			foreach(guest;guests) guest.ready(net.now);
			net.now++;
			assert(net.now<20_000);
		}
		assert(host.rules.delay>=1&&(slowest<30||host.rules.delay>1));
		Link[] links=[host];
		foreach(guest;guests) links~=guest;
		auto steps=new size_t[players];
		foreach(t;0..30_000){
			foreach(i,link;links){
				if(i&&!guests[i-1].ready(net.now)) continue;
				link.pump(net.now);
				// Everybody takes a step when there is one to take, and puts a word for a later one.
				if(steps[i]<200&&(steps[i]<link.sets.length||link.own.length==steps[i]+link.rules.delay)){
					if(link.own.length==steps[i]+link.rules.delay) link.put(wordOf(link.seat,link.own.length));
					if(steps[i]<link.sets.length) steps[i]++;
				}
			}
			net.now++;
			if(steps.all!(each=>each==200)) break;
		}
		assert(steps.all!(each=>each==200),text(seed," ",steps));
		foreach(link;links){
			assert(link.rules==host.rules&&link.sets[0..200]==host.sets[0..200]);
			foreach(step,set;link.sets[0..200]) foreach(seat,word;set) assert(word==(step<link.rules.delay?0:wordOf(cast(int)seat,step)));
		}
	}
}
unittest{ // Somebody leaves, somebody falls silent, and in the end the host is not there any more.
	auto net=new Net(5,0.1,20);
	auto host=new Host(net.at(0),"build",Rules(0,3,4),7);
	auto guests=iota(1,4).map!(i=>new Guest(net.at(i),"build",i,i==1?3:0)).array;
	while(!host.ready(net.now)|!guests.map!(each=>each.ready(net.now)).array.all||!guests.all!(each=>each.begun)) net.now++;
	assert(guests[0].seat==3&&guests[1..$].map!(each=>each.seat).array.sort.equal([1,2]));
	void run(int until,scope Link[] links...){
		foreach(i;0..until){
			net.now++;
			foreach(link;links){
				link.pump(net.now);
				if(link.own.length<link.sets.length+link.rules.delay) link.put(0);
			}
		}
	}
	run(500,host,guests[0],guests[1],guests[2]);
	assert(host.sets.length>20&&host.sets.all!(set=>set.all!(word=>word==0)));
	guests[0].leave(net.now);
	auto length=host.sets.length;
	run(1000,host,guests[1],guests[2]);
	assert(host.sets.length>length+20&&host.sets[$-1]==[0,0,0,gone]&&guests[1].sets[$-10]==[0,0,0,gone]);
	net.cut[2]=true; // the wire of the second guest
	length=host.sets.length;
	run(9000,host,guests[1],guests[2]);
	assert(host.sets.length<length+20&&!guests[1].lost);
	run(3000,host,guests[1],guests[2]);
	const other=guests[2].seat, quiet=guests[1].seat;
	assert(host.sets.length>length+100&&host.sets[$-1][quiet]==gone&&host.sets[$-1][other]==0);
	// That one goes on alone, and so does the last one when the host is gone.
	assert(guests[1].lost&&guests[1].sets[$-1][quiet]==0&&guests[1].sets[$-1].count(gone)==3);
	assert(host.needed);
	run(patience+500,guests[2]);
	assert(guests[2].lost&&guests[2].sets[$-1][other]==0&&guests[2].sets[$-1].count(gone)==3);
	host.pump(net.now); // what has come meanwhile
	assert(host.needed);
	net.now+=patience+1;
	host.pump(net.now);
	assert(!host.needed);
}
unittest{ // Who has another build, or comes too late, hears why not. Others can go on without the host's player.
	auto net=new Net(9,0,5);
	auto host=new Host(net.at(0),"build",Rules(0,3,2,2),7);
	auto other=new Guest(net.at(1),"other",1), good=new Guest(net.at(2),"build",2), late=new Guest(net.at(3),"build",3);
	while(!host.ready(net.now)|!good.ready(net.now)|other.ready(net.now)) net.now++;
	assert(other.refusal.canFind("another build")&&host.rules.delay==2);
	foreach(i;0..200){ net.now++; host.pump(net.now); late.ready(net.now); }
	assert(late.refusal.canFind("begun"));
	host.leave(net.now);
	foreach(i;0..2000){
		net.now++;
		host.relay(net.now);
		good.pump(net.now);
		if(good.own.length<good.sets.length+2) good.put(5);
	}
	assert(good.sets.length>50&&good.sets[$-1]==[gone,5]&&host.needed);
	good.leave(net.now);
	foreach(i;0..20){ net.now++; host.relay(net.now); }
	assert(!host.needed);
}
unittest{ // A difference between the games shows, and nonsense does no harm.
	auto net=new Net(3,0,3);
	auto host=new Host(net.at(0),"build",Rules(0,3,2),7);
	auto guest=new Guest(net.at(1),"build",1);
	auto nonsense=net.at(1), stranger=net.at(2);
	foreach(kind;0..12) foreach(length;[0,1,3,9,40]){
		const message=cast(const(ubyte)[])magic~cast(ubyte)kind~new ubyte[length];
		nonsense.send(message,0);
		stranger.send(message,1);
	}
	nonsense.send([1,2,3],0);
	stranger.send(Writer(Kind.begin).put(7).put(cast(ubyte)1).put(Rules(9,5,2,1)).data,1);
	while(!host.ready(net.now)|!guest.ready(net.now)) net.now++;
	assert(guest.rules==host.rules&&guest.rules.map==0);
	void go(){ foreach(i;0..20){ net.now++; host.pump(net.now); guest.pump(net.now); } }
	host.check(35,1234);
	guest.check(35,1234);
	go();
	host.check(70,1);
	guest.check(70,2);
	string said;
	host.told=(text){ said=text; };
	go();
	assert(said.canFind("step 70")&&!host.needed&&guest.lost&&guest.refusal.canFind("step 70"));
}
unittest{ // On a real network, as far as there is one in this computer.
	import core.thread: Thread, msecs;
	const port=cast(ushort)uniform(20_000,30_000);
	Internet there;
	try there=new Internet(port); catch(SocketException) return; // somebody else has it
	auto here=new Internet("localhost:"~port.to!string);
	int from;
	here.send([1,2,3],0);
	const(ubyte)[] got;
	foreach(i;0..1000){ got=there.receive(from); if(got) break; Thread.sleep(1.msecs); }
	assert(got==[1,2,3]&&from==0);
	there.send([4],from);
	foreach(i;0..1000){ got=here.receive(from); if(got) break; Thread.sleep(1.msecs); }
	assert(got==[4]&&from==0);
}

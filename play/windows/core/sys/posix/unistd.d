// SPDX-License-Identifier: GPL-2.0-or-later
//
// How the code from slq2d reads a file that is open already, for Windows, which has the same under other names.
// (The game does not do that, but it has to compile.)
module core.sys.posix.unistd;

private extern(C) nothrow @nogc{
	int _read(int,void*,uint);
	int _close(int);
	long _lseeki64(int,long,int);
}

nothrow @nogc:

ptrdiff_t read(int file,void* to,size_t most){ return _read(file,to,cast(uint)(most<int.max?most:int.max)); }
int close(int file){ return _close(file); }
long lseek(int file,long offset,int from){ return _lseeki64(file,offset,from); }

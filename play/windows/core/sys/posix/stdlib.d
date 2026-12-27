// SPDX-License-Identifier: GPL-2.0-or-later
//
// How the code from slq2d takes a variable out of the environment, for Windows. (The game does not do that,
// but it has to compile.)
module core.sys.posix.stdlib;

private extern(C) nothrow @nogc int _putenv_s(const char*,const char*);

/// There, that is to set it to nothing.
int unsetenv(const char* name) nothrow @nogc { return _putenv_s(name,""); }

// SPDX-License-Identifier: GPL-2.0-or-later
//
// The text screen that the original leaves behind when it ends, on the terminal that the
// program has been started from.
module terminal;

import std.array: appender;
import std.conv: to;
import std.stdio: File;

/// The characters of the PC, by their numbers.
private immutable dchar[256] characters=
	"\0☺☻♥♦♣♠•◘○◙♂♀♪♫☼►◄↕‼¶§▬↨↑↓→←∟↔▲▼"d~
	" !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~⌂"d~
	"ÇüéâäàåçêëèïîìÄÅÉæÆôöòûùÿÖÜ¢£¥₧ƒáíóúñÑªº¿⌐¬½¼¡«»░▒▓│┤╡╢╖╕╣║╗╝╜╛┐"d~
	"└┴┬├─┼╞╟╚╔╩╦╠═╬╧╨╤╥╙╘╒╓╫╪┘┌█▄▌▐▀αßΓπΣσµτΦΘΩδ∞φε∩≡±≥≤⌠⌡÷≈°∙·√ⁿ²■\u00A0"d;

/// Such a screen as text with the control sequences that terminals know: every other byte is a
/// character, and the one after it has its colour, that of what is behind it, and whether it blinks.
string asText(const ubyte[] cells,int columns=80){
	// Colours have the bits blue, green, red there, and red, green, blue in terminals.
	static int color(int number){ return (number&1)<<2|number&2|number>>2&1; }
	auto text=appender!string;
	foreach(row;0..cells.length/(2*columns)){
		int last=-1;
		foreach(column;0..columns){
			const place=2*(row*columns+column), look=cells[place+1];
			if(look!=last) text~="\x1b[0;"~(look&128?"5;":"")~to!string((look&8?90:30)+color(look&7))~";"~to!string(40+color(look>>4&7))~"m";
			last=look;
			const code=characters[cells[place]];
			text~=code?code:' ';
		}
		text~="\x1b[0m\n";
	}
	return text[];
}
unittest{
	assert(asText([65,7,0,7,219,0x9C,10,0],2)=="\x1b[0;37;40mA \x1b[0m\n\x1b[0;5;91;44m█\x1b[0;30;40m◙\x1b[0m\n");
	assert(characters[127]=='⌂'&&characters[128]=='Ç'&&characters[179]=='│'&&characters[196]=='─'&&characters[224]=='α'&&characters[254]=='■');
}

/// Whether this is a terminal that has room for so many characters.
bool holds(File file,int columns){
	version(Posix){
		import core.sys.posix.sys.ioctl: ioctl, TIOCGWINSZ, winsize;
		winsize size;
		return ioctl(file.fileno,TIOCGWINSZ,&size)==0&&size.ws_col>=columns;
	}else return false;
}

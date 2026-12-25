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

/// Leave such a screen behind, if this is a terminal that has room for it.
void leave(File file,const ubyte[] cells){
	enum columns=80;
	version(Posix){
		import core.sys.posix.sys.ioctl: ioctl, TIOCGWINSZ, winsize;
		winsize size;
		if(ioctl(file.fileno,TIOCGWINSZ,&size)==0&&size.ws_col>=columns) file.write(asText(cells));
	}else version(Windows){
		// A console has the same cells as the PC had, but none that blink.
		import core.sys.windows.wincon;
		CONSOLE_SCREEN_BUFFER_INFO info;
		if(!GetConsoleScreenBufferInfo(file.windowsHandle,&info)||info.dwSize.X<columns) return;
		auto text=new CHAR_INFO[](cells.length/2);
		foreach(i,ref cell;text){
			const code=characters[cells[2*i]];
			cell.UnicodeChar=cast(wchar)(code?code:' ');
			cell.Attributes=cells[2*i+1]&127;
		}
		const rows=cast(short)(text.length/columns);
		foreach(row;0..rows) file.writeln; // which makes room
		file.flush();
		GetConsoleScreenBufferInfo(file.windowsHandle,&info);
		const below=info.dwCursorPosition.Y;
		auto place=SMALL_RECT(0,cast(short)(below-rows),columns-1,cast(short)(below-1));
		WriteConsoleOutputW(file.windowsHandle,text.ptr,COORD(columns,rows),COORD(0,0),&place);
	}
}

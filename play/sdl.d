// SPDX-License-Identifier: GPL-2.0-or-later
//
// The part of SDL 2 that the program uses. It is loaded when a window is wanted, so
// that neither building the program nor playing a recording without one takes SDL.
module sdl;

import std.exception: enforce;
import std.string: toStringz;

struct SDL_Window;
struct SDL_Renderer;
struct SDL_Texture;
struct SDL_GameController;
struct SDL_Rect{ int x, y, w, h; }
struct SDL_Keysym{ int scancode, sym; ushort mod; uint unused; }
struct SDL_KeyboardEvent{ uint type, timestamp, windowID; ubyte state, repeat, padding2, padding3; SDL_Keysym keysym; }
struct SDL_TextInputEvent{ uint type, timestamp, windowID; char[32] text; }
struct SDL_MouseButtonEvent{ uint type, timestamp, windowID, which; ubyte button, state, clicks, padding1; int x, y; }
struct SDL_MouseWheelEvent{ uint type, timestamp, windowID, which; int x, y; uint direction; }
struct SDL_ControllerAxisEvent{ uint type, timestamp; int which; ubyte axis, padding1, padding2, padding3; short value; ushort padding4; }
struct SDL_ControllerButtonEvent{ uint type, timestamp; int which; ubyte button, state, padding1, padding2; }
struct SDL_ControllerDeviceEvent{ uint type, timestamp; int which; }
union SDL_Event{
	uint type;
	SDL_KeyboardEvent key;
	SDL_TextInputEvent text;
	SDL_MouseButtonEvent button;
	SDL_MouseWheelEvent wheel;
	SDL_ControllerAxisEvent axis;
	SDL_ControllerButtonEvent pad;
	SDL_ControllerDeviceEvent device;
	ubyte[128] padding;
}
struct SDL_AudioSpec{ int freq; ushort format; ubyte channels, silence; ushort samples, padding; uint size; extern(C) void function(void* data,ubyte* to,int length)nothrow @nogc callback; void* userdata; }

enum: uint{
	SDL_INIT_AUDIO=0x10, SDL_INIT_VIDEO=0x20, SDL_INIT_GAMECONTROLLER=0x2000,
	SDL_WINDOW_RESIZABLE=0x20, SDL_WINDOW_FULLSCREEN_DESKTOP=0x1001, SDL_WINDOW_ALLOW_HIGHDPI=0x2000,
	SDL_WINDOWPOS_CENTERED=0x2FFF0000,
	SDL_PIXELFORMAT_RGB24=0x17101803, SDL_TEXTUREACCESS_STREAMING=1,
	SDL_QUIT=0x100, SDL_KEYDOWN=0x300, SDL_KEYUP=0x301, SDL_TEXTINPUT=0x303, SDL_MOUSEBUTTONDOWN=0x401, SDL_MOUSEBUTTONUP=0x402,
	SDL_MOUSEWHEEL=0x403, SDL_CONTROLLERAXISMOTION=0x650, SDL_CONTROLLERBUTTONDOWN=0x651, SDL_CONTROLLERBUTTONUP=0x652,
	SDL_CONTROLLERDEVICEADDED=0x653, SDL_CONTROLLERDEVICEREMOVED=0x654, SDL_MOUSEWHEEL_FLIPPED=1,
}
version(LittleEndian) enum AUDIO_S16SYS=0x8010; else enum AUDIO_S16SYS=0x9010;
enum KMOD_LALT=0x100, KMOD_ALT=0x300;
enum: int{
	SDL_SCANCODE_A=4, SDL_SCANCODE_D=7, SDL_SCANCODE_E=8, SDL_SCANCODE_S=22, SDL_SCANCODE_W=26,
	SDL_SCANCODE_1=30, SDL_SCANCODE_0=39, SDL_SCANCODE_RETURN=40, SDL_SCANCODE_ESCAPE=41, SDL_SCANCODE_BACKSPACE=42,
	SDL_SCANCODE_TAB=43, SDL_SCANCODE_SPACE=44, SDL_SCANCODE_MINUS=45, SDL_SCANCODE_EQUALS=46, SDL_SCANCODE_COMMA=54,
	SDL_SCANCODE_PERIOD=55, SDL_SCANCODE_F1=58, SDL_SCANCODE_F10=67, SDL_SCANCODE_F11=68, SDL_SCANCODE_F12=69, SDL_SCANCODE_PAUSE=72, SDL_SCANCODE_RIGHT=79, SDL_SCANCODE_LEFT=80, SDL_SCANCODE_DOWN=81,
	SDL_SCANCODE_UP=82, SDL_SCANCODE_KP_MINUS=86, SDL_SCANCODE_KP_PLUS=87, SDL_SCANCODE_KP_ENTER=88, SDL_SCANCODE_LCTRL=224,
	SDL_SCANCODE_LSHIFT=225, SDL_SCANCODE_LALT=226, SDL_SCANCODE_RCTRL=228, SDL_SCANCODE_RSHIFT=229, SDL_SCANCODE_RALT=230,
	SDL_NUM_SCANCODES=512,
	SDL_BUTTON_LEFT=1, SDL_BUTTON_MIDDLE=2, SDL_BUTTON_RIGHT=3,
}

extern(C) __gshared nothrow @nogc{
	int function(uint flags) SDL_Init;
	void function() SDL_Quit;
	const(char)* function() SDL_GetError;
	int function(int display,SDL_Rect* area) SDL_GetDisplayUsableBounds;
	SDL_Window* function(const char* title,int x,int y,int w,int h,uint flags) SDL_CreateWindow;
	int function(SDL_Window* window,uint flags) SDL_SetWindowFullscreen;
	SDL_Renderer* function(SDL_Window* window,int index,uint flags) SDL_CreateRenderer;
	int function(SDL_Renderer* renderer,int w,int h) SDL_RenderSetLogicalSize;
	SDL_Texture* function(SDL_Renderer* renderer,uint format,int access,int w,int h) SDL_CreateTexture;
	int function(SDL_Texture* texture,const SDL_Rect* part,const void* pixels,int pitch) SDL_UpdateTexture;
	int function(SDL_Renderer* renderer) SDL_RenderClear;
	int function(SDL_Renderer* renderer,SDL_Texture* texture,const SDL_Rect* from,const SDL_Rect* to) SDL_RenderCopy;
	void function(SDL_Renderer* renderer) SDL_RenderPresent;
	int function(int toggle) SDL_ShowCursor;
	int function(int enabled) SDL_SetRelativeMouseMode;
	uint function(int* x,int* y) SDL_GetRelativeMouseState;
	void function(SDL_Window* window,int x,int y) SDL_WarpMouseInWindow;
	void function(SDL_Window* window,int* w,int* h) SDL_GetWindowSize;
	void function() SDL_StartTextInput;
	void function() SDL_StopTextInput;
	int function(SDL_Event* event) SDL_PollEvent;
	SDL_GameController* function(int device) SDL_GameControllerOpen;
	SDL_GameController* function(int instance) SDL_GameControllerFromInstanceID;
	void function(SDL_GameController* pad) SDL_GameControllerClose;
	uint function(const char* device,int capture,const SDL_AudioSpec* wanted,SDL_AudioSpec* got,int changes) SDL_OpenAudioDevice;
	void function(uint device,int pause) SDL_PauseAudioDevice;
	void function(uint device) SDL_LockAudioDevice;
	void function(uint device) SDL_UnlockAudioDevice;
}

version(Windows){
	import core.sys.windows.winbase: GetProcAddress, LoadLibraryA;
	private enum names=["SDL2.dll"]; // Windows looks where the program is first
	private void* open(const char* name){ return LoadLibraryA(name); }
	private void* find(const char* name){ return cast(void*)GetProcAddress(library,name); }
}else{
	import core.sys.posix.dlfcn: RTLD_NOW, dlopen, dlsym;
	private enum names=["libSDL2-2.0.so.0","libSDL2.so","libSDL2-2.0.0.dylib","libSDL2.dylib"];
	private void* open(const char* name){ return dlopen(name,RTLD_NOW); }
	private void* find(const char* name){ return dlsym(library,name); }
}
private __gshared void* library;

void loadSDL(){
	foreach(name;names) if(!library) library=open(name.toStringz);
	enforce(library,"cannot find SDL 2 ("~names[0]~")");
	static foreach(name;__traits(allMembers,sdl)) static if(is(typeof(*mixin(name))==function)){
		mixin(name)=functionOf!(typeof(mixin(name)))(name);
		enforce(mixin(name),"there is no "~name~" in this SDL");
	}
}
/// Any function of SDL, once that is there, or null if this SDL has none with that name.
F functionOf(F)(string name){ return cast(F)find(name.toStringz); }

// SPDX-License-Identifier: GPL-2.0-or-later
//
// What the threads in the code from slq2d take from POSIX, for Windows, which has the same
// under other names. Nothing there fails.
module core.sys.posix.pthread;

import core.sys.windows.winbase: INFINITE;
import core.sys.windows.windef: BOOL, DWORD;

private extern(Windows) nothrow @nogc{
	void AcquireSRWLockExclusive(pthread_mutex_t*);
	void ReleaseSRWLockExclusive(pthread_mutex_t*);
	BOOL SleepConditionVariableSRW(pthread_cond_t*,pthread_mutex_t*,DWORD,DWORD);
	void WakeAllConditionVariable(pthread_cond_t*);
}

nothrow @nogc:

/// SRWLOCK and CONDITION_VARIABLE, which begin as null.
struct pthread_mutex_t{ void* p; }
struct pthread_cond_t{ void* p; } /// ditto

int pthread_mutex_init(pthread_mutex_t* mutex,const void*){ *mutex=pthread_mutex_t.init; return 0; }
int pthread_mutex_lock(pthread_mutex_t* mutex){ AcquireSRWLockExclusive(mutex); return 0; }
int pthread_mutex_unlock(pthread_mutex_t* mutex){ ReleaseSRWLockExclusive(mutex); return 0; }
int pthread_cond_init(pthread_cond_t* condition,const void*){ *condition=pthread_cond_t.init; return 0; }
int pthread_cond_wait(pthread_cond_t* condition,pthread_mutex_t* mutex){ SleepConditionVariableSRW(condition,mutex,INFINITE,0); return 0; }
int pthread_cond_broadcast(pthread_cond_t* condition){ WakeAllConditionVariable(condition); return 0; }

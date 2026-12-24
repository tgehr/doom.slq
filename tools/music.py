# SPDX-License-Identifier: GPL-2.0-or-later
"""The songs and instruments of a WAD as tables, and what the music synthesizer needs.

What becomes of the events of a song follows mus2mid.c and midifile.c, and what they
do and the tables of frequencies and volumes are those of i_oplmusic.c, all of
Chocolate Doom (Copyright (C) 1993-1996 id Software, Inc.; Copyright (C) 2005-2014
Simon Howard).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import Collection

from tools import doom_info, doom_screens
from tools.tables import Table, packed_list
from tools.wad import Wad

# What a song consists of: a kind, a channel, and up to two numbers.
WAIT, OFF, ON, BEND, PROGRAM, VOLUME, SILENCE, END = range(8)
KINDS = ("WAIT", "OFF", "ON", "BEND", "PROGRAM", "VOLUME", "SILENCE", "END")
PERCUSSION = 15  # the channel for it
DRUMS = range(35, 82)  # the keys that it has instruments for

_EPISODES = tuple(f"D_E{episode}M{number}" for episode in range(1, 4) for number in range(1, 10))
# Those of the levels of Doom II.
_LEVELS = tuple(f"D_{name.upper()}" for name in """runnin stalks countd betwee doom the_da shawn ddtblu in_cit dead stlks2 theda2
doom2 ddtbl2 runni2 dead2 stlks3 romero shawn2 messag count2 ddtbl3 ampie theda3 adrian messg2 romer2 tense shawn3 openin
evil ultima""".split())
# By the numbers of src/state.slq: the lumps, of which the first counts that is there.
# The title of Doom has a version of its own for this kind of sound card.
SONGS: tuple[tuple[str, ...], ...] = (
    (), *((name,) for name in _EPISODES), ("D_INTER",), ("D_INTROA", "D_INTRO"), ("D_BUNNY",), ("D_VICTOR",),
    *((name,) for name in _LEVELS), ("D_READ_M",), ("D_DM2TTL",), ("D_DM2INT",),
)
# The levels of the fourth episode borrow theirs.
FOURTH_EPISODE = ("E3M4", "E3M2", "E3M3", "E1M5", "E2M7", "E2M4", "E2M6", "E2M5", "E1M9")

INSTRUMENTS = 128 + len(DRUMS)
INSTRUMENT = 32  # numbers for each
_FIXED, _DOUBLE = 1, 4


@dataclass(frozen=True)
class Event:
    kind: int
    channel: int = 0
    first: int = 0  # the key, the value, how many ticks of 1/140 s to wait, or how many events to go back at the end
    second: int = 0  # the volume of a note

    def packed(self) -> int:
        return self.kind | self.channel << 4 | self.first << 8 | self.second << 16


def level_lump(episode: int, number: int) -> str:
    """The song of a level."""
    if episode == doom_screens.DOOM_2:
        return _LEVELS[number - 1]
    return f"D_{FOURTH_EPISODE[number - 1]}" if episode == 4 else f"D_E{episode}M{number}"


def level_songs(commercial: bool) -> list[int]:
    """For every level that the game can have, the number of its song."""
    return [SONGS.index((level_lump(*place),)) for place in doom_screens.every_level(commercial)]


def song_lumps(places: Collection[tuple[int, int]]) -> set[str]:
    """What can be heard with these maps, of which episode and number are given."""
    levels = {level_lump(*place) for place in places}
    episodes = {episode for episode, _ in places}
    if doom_screens.DOOM_2 in episodes:
        cast = {"D_EVIL"} if (doom_screens.DOOM_2, doom_screens.LAST_MAP) in places else set()
        return levels | {"D_READ_M", "D_DM2TTL", "D_DM2INT"} | cast
    return levels | {"D_INTER", "D_INTRO", "D_INTROA", "D_VICTOR"} | ({"D_BUNNY"} if 3 in episodes else set())


def read_song(data: bytes) -> list[Event]:
    """The events of a song in MUS or MIDI format; none if it is anything else, or damaged."""
    return read_midi(data) if data[:4] == b"MThd" else read_mus(data) if data[:4] == b"MUS\x1a" else []


def read_mus(data: bytes) -> list[Event]:
    if len(data) < 16:
        return []
    place = struct.unpack_from("<H", data, 6)[0]
    channels: dict[int, int] = {}
    volumes = [127] * 16
    events: list[Event] = []

    def channel_of(number: int) -> int:
        """Channels are numbered in the order in which a song uses them, which matters when notes compete."""
        if number == PERCUSSION:
            return PERCUSSION
        if number not in channels:
            found = len(channels)
            # 9 is where MIDI has the percussion; the driver swaps it with 15.
            channels[number] = found if found < 9 else {15: 9}.get(found + 1, found + 1)
            events.append(Event(SILENCE, channels[number]))
        return channels[number]

    try:
        while True:
            head = data[place]
            place += 1
            channel, kind = channel_of(head & 15), head >> 4 & 7
            if kind == 0:
                events.append(Event(OFF, channel, data[place] & 127))
                place += 1
            elif kind == 1:
                key = data[place]
                place += 1
                if key & 128:
                    volumes[channel] = data[place] & 127
                    place += 1
                key, volume = key & 127, volumes[channel]
                if volume == 0:
                    events.append(Event(OFF, channel, key))
                elif channel != PERCUSSION or key in DRUMS:
                    events.append(Event(ON, channel, key, volume))
            elif kind == 2:
                events.append(Event(BEND, channel, data[place] >> 1))
                place += 1
            elif kind == 3:
                number = data[place]
                place += 1
                if not 10 <= number <= 14:
                    return []
                if number == 11:
                    events.append(Event(SILENCE, channel))
            elif kind == 4:
                number, value = data[place], data[place + 1]
                place += 2
                if number > 9:
                    return []
                if number == 0:
                    events.append(Event(PROGRAM, channel, value & 127))
                elif number == 3:
                    events.append(Event(VOLUME, channel, min(value, 127)))
            elif kind == 6:
                return [*events, Event(END, 0, len(events) + 1)]
            else:
                return []
            if head & 128:
                wait = 0
                while True:
                    wait = wait << 7 | data[place] & 127
                    place += 1
                    if data[place - 1] < 128:
                        break
                if wait:
                    events.append(Event(WAIT, 0, wait & 0xFFFFFF))
    except IndexError:
        return []


def read_midi(data: bytes) -> list[Event]:
    """All tracks as one list; of what happens at the same time, the first track comes first.

    Songs in MUS format have times in 1/140 s, and those of MIDI become such times,
    too: whatever happens in between happens at the next.  When a song begins again,
    it keeps the last tempo until it sets another one, so it can have another round
    behind the first, which is the one that is repeated.
    """
    events: list[tuple[int, int, int, int, int]] = []  # time, track, status and two numbers

    def number(place: int) -> tuple[int, int]:
        value = 0
        for place in range(place, place + 4):
            value = value << 7 | data[place] & 127
            if data[place] < 128:
                return value, place + 1
        raise ValueError("a number of more than four bytes")

    try:
        size, kind, tracks, division = struct.unpack_from(">IHHh", data, 4)
        if division < 0:  # frames a second, and parts of a frame
            division = -int(division / 256) * (division & 255)
        if size != 6 or kind > 1 or not tracks or not division:
            return []
        place, over = 14, 0
        for track in range(tracks):
            if data[place:place + 4] != b"MTrk":
                return []
            place += 8
            time = status = 0
            while True:
                wait, place = number(place)
                time += wait
                if data[place] & 128:
                    status = data[place]
                    place += 1
                if status in range(0x80, 0xF0):
                    values = 1 if status >> 4 in (0xC, 0xD) else 2
                    events.append((time, track, status, data[place], data[place + values - 1]))
                    place += values
                    continue
                if status not in (0xF0, 0xF7, 0xFF):
                    return []
                meaning = data[place] if status == 0xFF else -1
                length, place = number(place + (status == 0xFF))
                if meaning == 0x51 and length == 3:
                    events.append((time, track, status, int.from_bytes(data[place:place + 3], "big"), 0))
                place += length
                if meaning == 0x2F:
                    break
            over = max(over, time)
    except (IndexError, ValueError, struct.error):
        return []

    events.sort(key=lambda event: event[:2])
    first, tempo = _midi_round(events, over, division, 500_000)
    again, _ = _midi_round(events, over, division, tempo)
    if again == first:
        return [*first, Event(END, 0, len(first) + 1)]
    return [*first, Event(END, 0, 0), *again, Event(END, 0, len(again) + 1)]


def _midi_round(events: list[tuple[int, int, int, int, int]], over: int, division: int, tempo: int) -> tuple[list[Event], int]:
    """The events of a song with the times between them, and the tempo at the end, in microseconds a beat."""
    found: list[Event] = []
    before = reached = played = 0  # a time, the same in parts of a microsecond, and in ticks

    def advance(time: int) -> None:
        nonlocal before, reached
        reached += (time - before) * tempo
        before = time

    def wait() -> None:
        nonlocal played
        tick = -(-reached * 140 // (1_000_000 * division))
        if tick > played:
            found.append(Event(WAIT, 0, tick - played))
            played = tick

    for time, _, status, first, second in events:
        advance(time)
        if status == 0xFF:
            tempo = first
            continue
        kind, channel = status >> 4, {9: PERCUSSION, PERCUSSION: 9}.get(status & 15, status & 15)
        first, second = first & 127, second & 127
        if kind == 8 or kind == 9 and second == 0:
            event = Event(OFF, channel, first)
        elif kind == 9 and (channel != PERCUSSION or first in DRUMS):
            event = Event(ON, channel, first, second)
        elif kind == 11 and first == 7:
            event = Event(VOLUME, channel, second)
        elif kind == 11 and first == 123:
            event = Event(SILENCE, channel)
        elif kind == 12:
            event = Event(PROGRAM, channel, first)
        elif kind == 14:
            event = Event(BEND, channel, second)
        else:
            continue
        wait()
        found.append(event)
    advance(over)
    wait()
    return found, tempo


def longest_burst(events: list[Event]) -> int:
    """The most events between two waits, with the one that ends them."""
    longest = current = 0
    for event in events:
        current += 1
        if event.kind in (WAIT, END):
            longest, current = max(longest, current), 0
    return longest


def instrument_table(data: bytes) -> list[int]:
    """GENMIDI: for each instrument its flags, fine tuning and fixed note, and for each of its two voices
    five registers and the volume of both operators, the feedback, and the offset of its notes."""
    if len(data) < 8 + 36 * INSTRUMENTS:
        return [0] * INSTRUMENT * INSTRUMENTS
    found: list[int] = []
    for number in range(INSTRUMENTS):
        flags, tuning, note, *voices = struct.unpack_from("<HBB" + "6BB6Bxh" * 2, data, 8 + 36 * number)
        entry = [flags & (_FIXED | _DOUBLE), tuning, note]
        for voice in (voices[:14], voices[14:]):
            entry += voice
        found += entry + [0] * (INSTRUMENT - len(entry))
    return found


def compile_songs(wad: Wad, wanted: set[str]) -> list[list[Event]]:
    lumps = {lump.name: lump for lump in wad.lumps}
    songs = []
    for names in SONGS:
        name = next((name for name in names if name in wanted and name in lumps), None)
        name = f"D_{doom_info.said(name[2:].lower()).upper()}" if name else ""
        songs.append(read_song(wad.bytes(lumps[name])) if name in lumps else [])
    return songs


def music_tables(wad: Wad, songs: list[list[Event]]) -> list[Table]:
    lumps = {lump.name: lump for lump in wad.lumps}
    lengths = [len(song) for song in songs]
    i32 = "int[32]"
    return [
        # The first event of each song, or -1.
        ("assetSongFirst", i32, [sum(lengths[:number]) if lengths[number] else -1 for number in range(len(songs))]),
        packed_list("assetSongEvents", i32, [event.packed() for song in songs for event in song] or [0]),
        ("assetInstruments", i32, instrument_table(wad.bytes(lumps["GENMIDI"]) if "GENMIDI" in lumps else b"")),
        ("assetNoteFrequency", i32, list(NOTE_FREQUENCIES)),
        ("assetNoteVolume", i32, list(NOTE_VOLUMES)),
        ("assetLogSine", i32, log_sine()),
        ("assetPowerOfTwo", i32, power_of_two()),
    ]


# --- Tables of the chip, which is a Yamaha YM3812.
def log_sine() -> list[int]:
    """A quarter of a sine as attenuation, in steps of 1/256 of a factor of two."""
    return [round(-math.log2(math.sin((step + 0.5) * math.pi / 512)) * 256) for step in range(256)]


def power_of_two() -> list[int]:
    """What becomes of the last 8 bits of an attenuation."""
    return [2 * (1024 + round((2 ** ((255 - step) / 256) - 1) * 1024)) for step in range(256)]


# --- Tables of the driver.
# The register values for the frequencies of notes, 32 to a halftone; those from
# number 284 on repeat every octave.
NOTE_FREQUENCIES = tuple(int(value) for value in """
307 307 308 308 309 310 310 311 311 312 312 313 313 314 315 315 316 316 317 317 318 319 319 320 320 321 322 322
323 323 324 324 325 326 326 327 327 328 329 329 330 330 331 332 332 333 333 334 335 335 336 336 337 338 338 339
339 340 341 341 342 343 343 344 344 345 346 346 347 347 348 349 349 350 351 351 352 353 353 354 354 355 356 356
357 358 358 359 360 360 361 362 362 363 364 364 365 366 366 367 368 368 369 370 370 371 372 372 373 374 374 375
376 376 377 378 378 379 380 380 381 382 382 383 384 385 385 386 387 387 388 389 389 390 391 392 392 393 394 394
395 396 397 397 398 399 399 400 401 402 402 403 404 404 405 406 407 407 408 409 410 410 411 412 413 413 414 415
416 416 417 418 419 419 420 421 422 422 423 424 425 425 426 427 428 429 429 430 431 432 432 433 434 435 436 436
437 438 439 440 440 441 442 443 444 444 445 446 447 448 448 449 450 451 452 452 453 454 455 456 457 457 458 459
460 461 462 462 463 464 465 466 467 467 468 469 470 471 472 472 473 474 475 476 477 478 478 479 480 481 482 483
484 485 485 486 487 488 489 490 491 492 493 493 494 495 496 497 498 499 500 501 502 502 503 504 505 506 507 508
509 510 511 512 513 513 514 515 516 517 518 519 520 521 522 523 524 525 526 527 528 528 529 530 531 532 533 534
535 536 537 538 539 540 541 542 543 544 545 546 547 548 549 550 551 552 553 554 555 556 557 558 559 560 561 562
563 564 565 566 567 568 569 570 571 572 573 574 575 576 577 578 580 581 582 583 584 585 586 587 588 589 590 591
592 593 594 595 596 598 599 600 601 602 603 604 605 606 607 608 610 611 612 613 614 615 616 617 618 620 621 622
623 624 625 626 627 629 630 631 632 633 634 635 637 638 639 640 641 642 644 645 646 647 648 649 651 652 653 654
655 656 658 659 660 661 662 664 665 666 667 668 670 671 672 673 674 676 677 678 679 681 682 683 684 686 687 688
689 690 692 693 694 695 697 698 699 701 702 703 704 706 707 708 709 711 712 713 715 716 717 718 720 721 722 724
725 726 728 729 730 732 733 734 736 737 738 740 741 742 744 745 746 748 749 750 752 753 754 756 757 758 760 761
763 764 765 767 768 770 771 772 774 775 777 778 779 781 782 784 785 786 788 789 791 792 794 795 796 798 799 801
802 804 805 807 808 809 811 812 814 815 817 818 820 821 823 824 826 827 829 830 832 833 835 836 838 839 841 842
844 845 847 848 850 851 853 855 856 858 859 861 862 864 865 867 869 870 872 873 875 876 878 880 881 883 884 886
888 889 891 892 894 896 897 899 900 902 904 905 907 909 910 912 914 915 917 919 920 922 924 925 927 929 930 932
934 935 937 939 940 942 944 945 947 949 951 952 954 956 957 959 961 963 964 966 968 970 971 973 975 977 978 980
982 984 986 987 989 991 993 995 996 998 1000 1002 1004 1005 1007 1009 1011 1013 1014 1016 1018 1020 1022 876
""".split())
# Volumes of 0 to 127, as they are for the chip.
NOTE_VOLUMES = tuple(int(value) for value in """
0 1 3 5 6 8 10 11 13 14 16 17 19 20 22 23 25 26 27 29 30 32 33 34 36 37 39 41 43 45 47 49 50 52 54 55 57 59 60
61 63 64 66 67 68 69 71 72 73 74 75 76 77 79 80 81 82 83 84 84 85 86 87 88 89 90 91 92 92 93 94 95 96 96 97 98
99 99 100 101 101 102 103 103 104 105 105 106 107 107 108 109 109 110 110 111 112 112 113 113 114 114 115 115
116 117 117 118 118 119 119 120 120 121 121 122 122 123 123 123 124 124 125 125 126 126 127 127
""".split())

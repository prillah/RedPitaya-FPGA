"""
File to access lia_axil_regs registers using a python script

Rgeister map (these are the offsets from base address BASE_ADDR, see lia.axil.regs.v):
    0x00 FTW 32 bit, read and write
    0x04 AMP 16 bit, read and write (the upper 16 bits read as 0)
    0x0C ADC read only, IN2 is 31:16 bits (sign extended 14 bit ADC data) and IN1 is 15:0
    0x08,  unused, read 0 and writes are ignored
    0x10 X read only (demodulator out, signed 32 bit) -> reading X latches Y and COUNT of the same instant
    0x14 Y read only, signed 32 bit, value latched by last X read
    0x18 COUNT read only, unsigned 32 bit -> demodulator updates since reset (latched by the last X read)

Slave only decodes offset bits [4:2], so map repeats every 32 bytes

includes 2 versions of the same backend with the same two methods: write32() and read32():
    FakeRegisters is a pure python model of the hardware and is used to run tests on a pc beforehand
    DevMemRegisters is to communicate with real hardware through /dev/mem (on the board, as root)
"""

import mmap
import os

BASE_ADDR = 0x4000_0000     # set in tcl command and red pitaya docs: assign_bd_address -offset in system.tcl
MAP_SIZE = 0x1000           # address range :assign_bd_address -range: 4 KB (should be one Linux page)

REG_FTW = 0x00
REG_AMP = 0x04
REG_ADC = 0x0C
REG_X = 0x10
REG_Y = 0x14
REG_COUNT = 0x18

U32_MAX = 0xFFFF_FFFF



def _check_access(offset, value = None):
    """
    Reject access to hardware already at this stage, if address or value are non sensical
    """
    if not 0 <= offset < MAP_SIZE:
        raise ValueError(f"offset {offset:#x} outside the 4 KB window")
    if offset % 4:
        raise ValueError(f"offset {offset:#x} is not 32-bit aligned")
    if value is not None and not 0 <= value <= U32_MAX:
        raise ValueError(f"value {value} does not fit in 32 bits")



class FakeRegisters:
    """
    Should behave like lia_axil_regs.v, used to test software without hardware
    """

    def __init__(self):
        self.ftw = 0
        self.amp = 0
        self.adc_a = 0  # simulated adc samples (inputs of hardware, not the registers!)
        self.adc_b = 0
        self.res_x = 0           # simulated demodulator output (signed), also an input of the hardware
        self.res_y = 0
        self.res_count = 0
        self._y_hold = 0         # registers inside the slave, latched by every read of X
        self._count_hold = 0
        self.writes = []    # log of (offset, value) pairs for tests to check what was written

    def write32(self, offset, value):
        _check_access(offset, value)
        self.writes.append((offset, value))
        index = (offset >> 2) & 0b111    # only bits [3:2] matter
        if index == 0:
            self.ftw = value
        elif index == 1:
            self.amp = value & 0xFFFF   # only 16 bits exist in hardware for amp register
        # index 2 and 3 are ignaored/unused, no write

    def read32(self, offset):
        _check_access(offset)
        index = (offset >> 2) & 0b111
        adc_word = ((self.adc_b & 0xFFFF) << 16) | (self.adc_a & 0xFFFF)   # packed like the hardware
        if index == 4:                          # reading X latches Y and COUNT, like the hardware
            self._y_hold = self.res_y & U32_MAX
            self._count_hold = self.res_count & U32_MAX
        return {0: self.ftw, 1: self.amp, 3: adc_word, 4: self.res_x & U32_MAX,
                5: self._y_hold, 6: self._count_hold}.get(index, 0)

    def close(self):    # nothing to really close, so just pass/do nothing
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()



class DevMemRegisters:
    """
    Used for real hardware access through /dev/mem.
    Must be run as root on the board and only while bitstream is loaded (otherwise an access hangs the CPU)

    Every acces is meant to be only one 32 bit read or write.
    memory is accessed through memoryview with format 'I' (unsigned 32 bit) -> CPython moves each element as one 4-byte word
    If one would copy bytes instead (eg mm[0:4] = data and not mem[0] = data) may be split into byte accesses, 
    which would reach the slave as 4 AXI writes with WSTRB 0001, 0010, ... and briefly give the DDS a half-updated FTW.
    """

    def __init__(self, base=BASE_ADDR, size=MAP_SIZE, path="/dev/mem"):
        # path should only be changed by tests which map ordinary file

        # os.open returns a file descriptor (thus fd name, start with underscore since its internal detail that shouldnt be touched)
        # os.O_RDWR | os.O_SYNC are bitmasks combined using OR -> O_RDWR asks for read and write
        # -> O_SYNC makes mapping uncached, so every access goes out on the bus instead of into the CPU cache
        self._fd = os.open(path, os.O_RDWR | os.O_SYNC)

        try:
            self._mm = mmap.mmap(self._fd, size, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset = base)
        except Exception:
            os.close(self._fd)  # need to close file descriptor of something fails, otherwise will stay open forever
            raise
        # try mapping the fils
        # self._fd tells which file to map, size is how many bytes (here 4096), MAP_SHARED: writes go to the real target (/dev/mem, so the hardware), not to a private copy
        # PROT_READ | PROT_WRITE: the mapped memory may be read and written.
        # offset=base: where in the file to start. For /dev/mem, the file position is the physical address, so offset=0x4000_0000 means your registers. It must be a multiple of the page size, 4 KB.


        self._words = memoryview(self._mm).cast("I")    # the page as 1024 uint32 words
        # memoryview(self._mm) gives direct access to the mapped bytes without copying them.
        if self._words.itemsize != 4:
            self.close()
            raise RuntimeError("unsigned int is not 32 bits on this platform")

    def write32(self, offset, value):
        _check_access(offset, value)
        self._words[offset//4] = value   # // is integer division such that 0x04 becomes 1 and 0x00 0
        # Assigning to self._words[1] stores one 32-bit word at byte 4 of the page
        # i.e. at physical address 0x4000_0004, which the CPU turns into one AXI write to AMP

        # slave only stores bottom 16 bit for AMP register so no need to do that here

    def read32(self, offset):
        _check_access(offset)
        return self._words[offset // 4]

    def close(self):
        # cleaning up in reverse order of creation: first the view, then map, then file descriptor
        if getattr(self, "_words", None) is not None:
            self._words.release()   # release for memoryview
            self._words = None
        if getattr(self, "_mm", None ) is not None:  # getattr(obj, "name", None) returns None if the name of the attribute does not exist (obj.name or getattr(obj, "name") would raise a Attribute error)
            self._mm.close()    # mmap object owns an operating-system resource -> region of program’s address space mapped onto /dev/mem. close() asks operating system to remove the mapping
            self._mm = None
        if getattr(self, "_fd", None) is not None:
            os.close(self._fd)  # self._fd is just an integer. The integer is the operating system’s number for the open file /dev/mem. To close it, call the function os.close with that number, which performs the system call close.
            self._fd = None

    # make an object usable with with (with DevMemRegisters() as regs:   # __enter__ runs; its return value becomes 'regs')
    # leaving the block, by any route, runs __exit__, so close() always happens
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
    


































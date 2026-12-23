// Routes C++ allocations to TBB's scalable allocator. Slicing allocates many small blocks from all threads at once, which
// contend for the locks of the Windows heap.

#include <tbb/scalable_allocator.h>

#include <cstddef>
#include <cstdlib>
#include <malloc.h>
#include <new>

// Frees a block with `original_free` if another module's allocator owns it.
extern "C" void __TBB_malloc_safer_free(void *ptr, void (*original_free)(void *));

namespace {

template<typename Allocate> void *allocate_or_throw(Allocate allocate)
{
    for (;;) {
        if (void *ptr = allocate())
            return ptr;
        if (const std::new_handler handler = std::get_new_handler())
            handler();
        else
            throw std::bad_alloc();
    }
}

void *allocate(std::size_t size)
{
    return allocate_or_throw([size] { return scalable_malloc(size); });
}

void *allocate(std::size_t size, std::align_val_t alignment)
{
    return allocate_or_throw([size, alignment] { return scalable_aligned_malloc(size, std::size_t(alignment)); });
}

// Large blocks go back to the system when they are freed. By default the allocator keeps up to several hundred MB of them.
const int large_blocks_not_kept = scalable_allocation_mode(TBBMALLOC_SET_SOFT_HEAP_LIMIT, 1);

void release(void *ptr) noexcept { __TBB_malloc_safer_free(ptr, std::free); }
void release_aligned(void *ptr) noexcept { __TBB_malloc_safer_free(ptr, _aligned_free); }

} // namespace

void *operator new(std::size_t size) { return allocate(size); }
void *operator new[](std::size_t size) { return allocate(size); }
void *operator new(std::size_t size, const std::nothrow_t &) noexcept { return scalable_malloc(size); }
void *operator new[](std::size_t size, const std::nothrow_t &) noexcept { return scalable_malloc(size); }
void *operator new(std::size_t size, std::align_val_t alignment) { return allocate(size, alignment); }
void *operator new[](std::size_t size, std::align_val_t alignment) { return allocate(size, alignment); }
void *operator new(std::size_t size, std::align_val_t alignment, const std::nothrow_t &) noexcept { return scalable_aligned_malloc(size, std::size_t(alignment)); }
void *operator new[](std::size_t size, std::align_val_t alignment, const std::nothrow_t &) noexcept { return scalable_aligned_malloc(size, std::size_t(alignment)); }

void operator delete(void *ptr) noexcept { release(ptr); }
void operator delete[](void *ptr) noexcept { release(ptr); }
void operator delete(void *ptr, std::size_t) noexcept { release(ptr); }
void operator delete[](void *ptr, std::size_t) noexcept { release(ptr); }
void operator delete(void *ptr, const std::nothrow_t &) noexcept { release(ptr); }
void operator delete[](void *ptr, const std::nothrow_t &) noexcept { release(ptr); }
void operator delete(void *ptr, std::align_val_t) noexcept { release_aligned(ptr); }
void operator delete[](void *ptr, std::align_val_t) noexcept { release_aligned(ptr); }
void operator delete(void *ptr, std::size_t, std::align_val_t) noexcept { release_aligned(ptr); }
void operator delete[](void *ptr, std::size_t, std::align_val_t) noexcept { release_aligned(ptr); }
void operator delete(void *ptr, std::align_val_t, const std::nothrow_t &) noexcept { release_aligned(ptr); }
void operator delete[](void *ptr, std::align_val_t, const std::nothrow_t &) noexcept { release_aligned(ptr); }

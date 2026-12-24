//! AVX2 versions of four of the title's hot job functions, each replacing the
//! title's function whole: the map lookup, the sphere selection, the bucket
//! recycling and the job graph's dependency release.
//!
//! Ported from PengVIn `apps/pengvin/src/title/native_jobs.rs` (GPL-3.0), same
//! game build; the sites are `larp_game::hooks::NativeJobs`. Turned on by
//! `LARP_FAST_CPU_JOBS=1` (off by default, untested in play). Original work:
//! <https://github.com/20ktoolie/20kVI> (GPL-3.0), from PengVIn.
#![allow(clippy::missing_safety_doc)]

use larp_game::hooks::NativeJobs;
use larp_loader::replace;
use std::arch::x86_64::*;

/// Replaces each job whose entry is the title's, each on its own (the four
/// share nothing); a job whose entry differs, or that the CPU cannot run (no
/// AVX2, FMA or POPCNT), keeps the title's. The names of those replaced.
///
/// # Safety
/// The image at `base` is the one `jobs` is for, and no title thread runs yet.
pub(crate) unsafe fn install(base: usize, jobs: &NativeJobs) -> Vec<&'static str> {
    let mut placed = Vec::new();
    let mut place = |name: &'static str, job: larp_game::hooks::Function, with: usize| {
        // SAFETY: the caller's; `replace` compares the entry before it writes.
        match unsafe { replace(base + job.rva, job.entry, with) } {
            Ok(()) => placed.push(name),
            Err(e) => tracing::warn!(name, error = %e, "fast CPU jobs: keeping the title's"),
        }
    };
    place("index_lookup", jobs.index_lookup, lookup as *const () as usize);
    if !is_x86_feature_detected!("avx2") {
        return placed;
    }
    if is_x86_feature_detected!("fma") && is_x86_feature_detected!("popcnt") {
        place("sphere_select", jobs.sphere_select, select as *const () as usize);
    }
    place("recycle_buckets", jobs.recycle_buckets, recycle as *const () as usize);
    place("release_dependencies", jobs.release_dependencies, release_dependencies as *const () as usize);
    placed
}

#[derive(Clone, Copy)]
#[repr(C)]
struct Spheres {
    count: i32,
    x: *const f32,
    y: *const f32,
    z: *const f32,
    radius_squared: *const f32,
}

#[repr(align(64))]
struct Lookup([[u8; 8]; 256]);

static PACK: Lookup = {
    let mut rows = [[0; 8]; 256];
    let mut mask = 0usize;
    while mask < 256 {
        let mut bits = mask;
        let mut row = [mask.trailing_ones() as u8; 8];
        let mut i = 0;
        while bits != 0 {
            row[i] = bits.trailing_zeros() as u8;
            bits &= bits - 1;
            i += 1;
        }
        rows[mask] = row;
        mask += 1;
    }
    Lookup(rows)
};

#[target_feature(enable = "avx2,fma,popcnt")]
unsafe extern "win64" fn select(
    indices: *mut u32,
    distances: *mut f32,
    written: u32,
    spheres: *const Spheres,
    first: u32,
    end: u32,
    center: *const f32,
) -> u32 {
    match end.checked_sub(first) {
        None | Some(0) => written,
        Some(1) => unsafe {
            compact::<1>(indices, distances, written, spheres, first, end, center)
        },
        Some(2) => unsafe {
            select_batches::<2>(indices, distances, written, spheres, first, end, center)
        },
        _ => unsafe {
            select_batches::<0>(indices, distances, written, spheres, first, end, center)
        },
    }
}

#[inline(never)]
#[target_feature(enable = "avx2,fma,popcnt")]
unsafe extern "win64" fn select_batches<const N: u32>(
    indices: *mut u32,
    distances: *mut f32,
    written: u32,
    spheres: *const Spheres,
    first: u32,
    end: u32,
    center: *const f32,
) -> u32 {
    unsafe { compact::<N>(indices, distances, written, spheres, first, end, center) }
}

#[inline(always)]
unsafe fn compact<const N: u32>(
    indices: *mut u32,
    distances: *mut f32,
    mut written: u32,
    spheres: *const Spheres,
    first: u32,
    end: u32,
    center: *const f32,
) -> u32 {
    unsafe {
        let spheres = *spheres;
        let count = _mm256_set1_epi32(spheres.count);
        let x = _mm256_set1_ps(*center);
        let y = _mm256_set1_ps(*center.add(1));
        let z = _mm256_set1_ps(*center.add(2));
        let lanes = _mm256_setr_epi32(0, 1, 2, 3, 4, 5, 6, 7);
        let mut ids = _mm256_or_si256(_mm256_set1_epi32((first << 3) as i32), lanes);
        let blocks = if N == 0 { end - first } else { N };
        for i in 0..blocks {
            let block = first + i;
            let start = block as usize * 8;
            let dx = _mm256_sub_ps(_mm256_loadu_ps(spheres.x.add(start)), x);
            let dy = _mm256_sub_ps(_mm256_loadu_ps(spheres.y.add(start)), y);
            let dz = _mm256_sub_ps(_mm256_loadu_ps(spheres.z.add(start)), z);
            let xy = _mm256_fmadd_ps(dy, dy, _mm256_mul_ps(dx, dx));
            let d2 = _mm256_fmadd_ps(dz, dz, xy);
            let radius = _mm256_loadu_ps(spheres.radius_squared.add(start));
            let inside = _mm256_cmp_ps::<_CMP_LE_OS>(d2, radius);
            let valid = _mm256_and_ps(inside, _mm256_castsi256_ps(_mm256_cmpgt_epi32(count, ids)));
            let mask = _mm256_movemask_ps(valid) as u8;
            if mask != 0 {
                let order = _mm256_cvtepu8_epi32(_mm_loadl_epi64(
                    PACK.0[usize::from(mask)].as_ptr().cast(),
                ));
                let positions = _mm256_and_si256(ids, _mm256_castps_si256(valid));
                let values = _mm256_and_ps(d2, valid);
                _mm256_storeu_si256(
                    indices.add(written as usize).cast(),
                    _mm256_permutevar8x32_epi32(positions, order),
                );
                _mm256_storeu_ps(
                    distances.add(written as usize),
                    _mm256_permutevar8x32_ps(values, order),
                );
                written = written.wrapping_add(mask.count_ones());
            }
            ids = _mm256_add_epi32(ids, _mm256_set1_epi32(8));
        }
    }
    written
}

#[repr(C)]
struct Buckets {
    slots: *mut *mut Node,
    capacity: u32,
    _reserved: u32,
    count: u32,
    _storage: [u8; 20],
    free: *mut Node,
}

#[repr(C)]
struct Node {
    free_next: *mut Node,
    _payload: [u8; 24],
    next: *mut Node,
}

const _: () = {
    assert!(std::mem::offset_of!(Buckets, count) == 0x10);
    assert!(std::mem::offset_of!(Buckets, free) == 0x28);
    assert!(std::mem::offset_of!(Node, next) == 0x20);
};

#[target_feature(enable = "avx2")]
unsafe extern "win64" fn recycle(owner: *mut u8) -> *mut Buckets {
    unsafe {
        let table = owner.add(0xf0010).cast::<*mut Buckets>().read();
        let capacity = (*table).capacity as usize;
        let mut left = (*table).count;
        if left != 0 && capacity != 0 {
            let slots = (*table).slots;
            let mut head = (*table).free;
            let mut i = 0;
            while left != 0 && capacity - i >= 16 {
                let mut used = 0;
                for j in (0..16).step_by(4) {
                    let row = _mm256_loadu_si256(slots.add(i + j).cast());
                    let empty = _mm256_cmpeq_epi64(row, _mm256_setzero_si256());
                    used |= (!(_mm256_movemask_pd(_mm256_castsi256_pd(empty)) as u32) & 15) << j;
                }
                while used != 0 && left != 0 {
                    let at = i + used.trailing_zeros() as usize;
                    used &= used - 1;
                    release_chain(slots.add(at), &mut head, &mut left);
                }
                i += 16;
            }
            while left != 0 && i < capacity {
                if !slots.add(i).read().is_null() {
                    release_chain(slots.add(i), &mut head, &mut left);
                }
                i += 1;
            }
            (*table).free = head;
        }
        (*table).count = 0;
        owner.add(0xf001c).cast::<u32>().write(0x3000);
        table
    }
}

#[inline(always)]
unsafe fn release_chain(slot: *mut *mut Node, head: &mut *mut Node, left: &mut u32) {
    unsafe {
        let mut node = slot.read();
        while !node.is_null() {
            let next = (*node).next;
            (*node).free_next = *head;
            *head = node;
            *left = left.wrapping_sub(1);
            node = next;
        }
        slot.write(std::ptr::null_mut());
    }
}

#[repr(C)]
#[derive(Clone, Copy)]
struct Pair {
    key: u32,
    value: u32,
}

#[repr(C)]
struct Indices {
    _header: [u8; 24],
    capacity: u32,
    entries: u32,
    slots: *const Pair,
    single: *const u8,
    _rest: [u8; 60],
    count: u16,
}

const _: () = {
    assert!(std::mem::offset_of!(Indices, slots) == 0x20);
    assert!(std::mem::offset_of!(Indices, single) == 0x28);
    assert!(std::mem::offset_of!(Indices, count) == 0x6c);
};

unsafe extern "win64" fn lookup(map: *const Indices, key: u32, result: *mut u32) -> bool {
    unsafe {
        if (*map).entries == 0 {
            let count = (*map).count as u32;
            if key < count {
                result.write_unaligned(key);
                return true;
            }
            if count == 1 && (*map).single.add(0x1c).cast::<u32>().read() == key {
                result.write_unaligned(0);
                return true;
            }
            return false;
        }
        let capacity = (*map).capacity;
        if key == u32::MAX || capacity == 0 {
            return false;
        }
        let mask = capacity - 1;
        let mut index = key & mask;
        let slots = (*map).slots;
        loop {
            let pair = slots.add(index as usize);
            let found = (*pair).key;
            if found == key {
                result.write_unaligned((*pair).value);
                return true;
            }
            if found == u32::MAX {
                return false;
            }
            index = (index + 1) & mask;
        }
    }
}

#[target_feature(enable = "avx2")]
unsafe extern "win64" fn release_dependencies(graph: *mut u8, job: i16) {
    const STRIDE: usize = 0x220;
    unsafe {
        let rows = graph.add(0x1aa0).cast::<*const u8>().read();
        let row = rows.add(job as u32 as usize * STRIDE);
        let counts = graph.add(0x310);
        let update = |offset: usize, half: bool| {
            let load = |p: *const u8| {
                if half {
                    _mm256_zextsi128_si256(_mm_loadu_si128(p.cast()))
                } else {
                    _mm256_loadu_si256(p.cast())
                }
            };
            let store = |p: *mut u8, value| {
                if half {
                    _mm_storeu_si128(p.cast(), _mm256_castsi256_si128(value));
                } else {
                    _mm256_storeu_si256(p.cast(), value);
                }
            };
            let mut borrow = load(row.add(offset));
            let mut pending = _mm256_setzero_si256();
            for bit in 0..7 {
                let plane = counts.add(bit * STRIDE + offset);
                let old = load(plane);
                let next = _mm256_xor_si256(old, borrow);
                borrow = _mm256_andnot_si256(old, borrow);
                pending = _mm256_or_si256(pending, next);
                store(plane, next);
            }
            store(counts.add(7 * STRIDE + offset), pending);
        };
        let head = counts.addr() & 16;
        if head != 0 {
            update(0, true);
        }
        for offset in (head..STRIDE - head).step_by(32) {
            update(offset, false);
        }
        if head != 0 {
            update(STRIDE - 16, true);
        }
        graph.add(0x1850).write(1);
    }
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn select_keeps_the_spheres_around_the_point_in_order() {
        if !(is_x86_feature_detected!("avx2") && is_x86_feature_detected!("fma")) {
            return;
        }
        let n = 21;
        let x: Vec<f32> = (0..24).map(|i| i as f32).collect();
        let y = vec![0.0f32; 24];
        let z = vec![0.0f32; 24];
        let r2: Vec<f32> = (0..24).map(|i| if i % 3 == 0 { 100.0 } else { 0.25 }).collect();
        let spheres = Spheres { count: n, x: x.as_ptr(), y: y.as_ptr(), z: z.as_ptr(), radius_squared: r2.as_ptr() };
        let center = [5.0f32, 0.0, 0.0];
        let mut indices = [u32::MAX; 40];
        let mut distances = [f32::NAN; 40];
        // SAFETY: three blocks of eight spheres, room for every lane written.
        let written = unsafe { select(indices.as_mut_ptr(), distances.as_mut_ptr(), 2, &spheres, 0, 3, center.as_ptr()) };
        let expected: Vec<u32> =
            (0..n as u32).filter(|&i| (i as f32 - 5.0).powi(2) <= r2[i as usize]).collect();
        assert_eq!(written as usize, 2 + expected.len());
        assert_eq!(&indices[2..written as usize], expected.as_slice());
        for (k, &i) in expected.iter().enumerate() {
            assert_eq!(distances[2 + k], (i as f32 - 5.0).powi(2));
        }
    }

    #[test]
    fn lookup_probes_until_the_key_or_an_empty_slot() {
        let mut slots = [Pair { key: u32::MAX, value: 0 }; 8];
        slots[3] = Pair { key: 11, value: 70 };
        slots[4] = Pair { key: 3, value: 71 };
        let map = Indices {
            _header: [0; 24],
            capacity: 8,
            entries: 2,
            slots: slots.as_ptr(),
            single: std::ptr::null(),
            _rest: [0; 60],
            count: 0,
        };
        let mut out = 0u32;
        // SAFETY: a map of the title's layout, alive through the calls.
        unsafe {
            assert!(lookup(&map, 11, &mut out) && out == 70);
            assert!(lookup(&map, 3, &mut out) && out == 71);
            assert!(!lookup(&map, 5, &mut out));
            assert!(!lookup(&map, u32::MAX, &mut out));
        }
        let identity = Indices { entries: 0, count: 4, ..map };
        // SAFETY: as above; no slots are read without entries.
        unsafe {
            assert!(lookup(&identity, 2, &mut out) && out == 2);
            assert!(!lookup(&identity, 9, &mut out));
        }
    }

    #[test]
    fn recycle_puts_every_chain_on_the_free_list() {
        if !is_x86_feature_detected!("avx2") {
            return;
        }
        let mut nodes: Vec<Node> =
            (0..5).map(|_| Node { free_next: std::ptr::null_mut(), _payload: [0; 24], next: std::ptr::null_mut() }).collect();
        let mut p: Vec<*mut Node> = nodes.iter_mut().map(|n| n as *mut Node).collect();
        // SAFETY: the nodes outlive the test.
        unsafe { (*p[0]).next = p[1] };
        let mut slots = vec![std::ptr::null_mut::<Node>(); 20];
        slots[2] = p[0];
        slots[17] = p[2];
        slots[19] = p[3];
        let mut table = Buckets {
            slots: slots.as_mut_ptr(),
            capacity: 20,
            _reserved: 0,
            count: 4,
            _storage: [0; 20],
            free: p[4],
        };
        let mut owner = vec![0u8; 0xf0020];
        // SAFETY: the owner's word at +0xf0010 points at the table.
        unsafe {
            owner.as_mut_ptr().add(0xf0010).cast::<*mut Buckets>().write_unaligned(&mut table);
            recycle(owner.as_mut_ptr());
        }
        assert!(slots.iter().all(|s| s.is_null()));
        assert_eq!(table.count, 0);
        let mut free = 0;
        let mut at = table.free;
        while !at.is_null() {
            free += 1;
            // SAFETY: a node of the test's.
            at = unsafe { (*at).free_next };
        }
        assert_eq!(free, 5);
        assert_eq!(u32::from_le_bytes(owner[0xf001c..0xf0020].try_into().unwrap()), 0x3000);
    }

    #[test]
    fn release_takes_one_from_each_dependent_count() {
        if !is_x86_feature_detected!("avx2") {
            return;
        }
        const STRIDE: usize = 0x220;
        let mut graph = vec![0u8; 0x1aa8];
        let row: Vec<u8> = (0..STRIDE * 2).map(|i| if i % 7 == 0 { 0b1010_0101 } else { 0 }).collect();
        // Counts in bit planes: lane value 5 (planes 0 and 2) for every bit of every byte.
        for b in 0..STRIDE {
            graph[0x310 + b] = 0xff;
            graph[0x310 + 2 * STRIDE + b] = 0xff;
        }
        // SAFETY: the graph's word at +0x1aa0 points at its rows; job 1's row is the second.
        unsafe {
            graph.as_mut_ptr().add(0x1aa0).cast::<*const u8>().write_unaligned(row.as_ptr());
            release_dependencies(graph.as_mut_ptr(), 1);
        }
        for b in 0..STRIDE {
            let taken = row[STRIDE + b];
            for bit in 0..8 {
                let count: u32 = (0..7).map(|p| u32::from(graph[0x310 + p * STRIDE + b] >> bit & 1) << p).sum();
                let want = if taken >> bit & 1 != 0 { 4 } else { 5 };
                assert_eq!(count, want, "byte {b} bit {bit}");
            }
        }
        assert_eq!(graph[0x1850], 1);
    }
}

# Methodology

## 1. Problem

Find every prime number in the range `[2, N]`, where `N` is supplied by the
user, and compare a single-threaded solution with an OpenMP multi-threaded
solution.

## 2. Primality test

`isPrime(n)` uses trial division:

1. Return `false` if `n < 2`.
2. Try every divisor `i` from 2 while `i <= n / i` (equivalent to
   `i <= sqrt(n)` without the overflow risk of `i * i`).
3. Return `false` on the first divisor found, otherwise `true`.

Cost per number is `O(sqrt(n))`, so larger numbers take longer to check.
Primes are the most expensive case because the loop never exits early.

## 3. Sequential algorithm

```
for i = 2 .. N:
    if isPrime(i): append i to primes
```

## 4. Parallel algorithm

1. `omp_set_num_threads(T)` requests `T` threads.
2. A `#pragma omp parallel` region starts the thread team.
3. `#pragma omp for schedule(static)` splits `[2, N]` into `T` contiguous
   blocks, one per thread, in thread-id order.
4. Each thread appends primes to its own vector `localPrimes[threadId]`, so
   no locking is needed and there are no data races.
5. After the region ends, the thread-local vectors are joined in thread-id
   order. Because the blocks are contiguous and ordered, the final vector is
   already sorted and needs no extra sort.

### Load imbalance with static scheduling

Checking larger numbers costs more, so with `schedule(static)` the thread
that gets the last block does the most work, and the other threads finish
early and wait. This limits speedup. Comparing `static` with `dynamic` and
`guided` scheduling is listed as a future improvement in the README.

## 5. Timing

- Both implementations are timed with `std::chrono::steady_clock`.
  On some MinGW toolchains `high_resolution_clock` only ticks once per
  millisecond, which is too coarse for small inputs.
- Only the prime search is timed. Reading input and printing results are
  not included.
- The parallel time includes creating the OpenMP threads. This overhead is
  real and is why small inputs run slower in parallel.

## 6. Metrics

- **Speedup** = `T_sequential / T_parallel`
- **Efficiency** = `Speedup / Threads` (× 100 for a percentage)

## 7. Benchmark procedure

1. Build once with `-O2 -fopenmp` and use the same binary for every run.
2. Input limits: 100,000, 500,000 and 1,000,000.
3. Thread counts: 1, 2, 4, 8, 12, 16 (up to the number of logical processors).
4. Run each (limit, threads) pair at least 5 times.
5. Record every run in `results/benchmark_results.csv`, then average the runs.
6. Check that `Results match: Yes` for every run.
7. Record the CPU model, core/thread count, OS, and `g++ --version` output.

## 8. Correctness checks

The program compares the full sequential and parallel result vectors and
checks that the parallel result is strictly ascending (sorted, no
duplicates). Known prime counts are listed in `tests/test_cases.md`.

## 9. Automated benchmark and graphs

`src/benchmark.cpp` implements the procedure in section 7:

- Before measuring, it makes one untimed parallel call. The first OpenMP
  parallel region in a program creates the thread pool, and that one-off
  cost would otherwise be added to the first measured run only.
- For each run it times the sequential and parallel searches back to back
  and checks that their results are identical.
- Every run is written to `results/benchmark_results.csv`.

`scripts/plot_results.py` averages the runs for each configuration and
draws the graphs. Speedup is calculated from the averages
(mean sequential time ÷ mean parallel time) rather than by averaging the
per-run ratios, because a single unusually fast or slow run distorts a
ratio more than a mean. The execution-time graph shows the range between
the fastest and slowest run as a shaded band, so unstable configurations
are visible.

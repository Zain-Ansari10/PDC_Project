# Parallel Prime Number Finder Using OpenMP

**Course:** Parallel and Distributed Computing (PDC)\
**Programming Language:** C++\
**Parallel Computing Framework:** OpenMP\
**Compiler:** GCC (`g++`)\
**Development Environment:** Visual Studio Code or any C++ editor

## 1. Project Overview

The Parallel Prime Number Finder identifies all prime numbers from 2 up
to a user-provided upper limit. It provides two implementations:

-   **Sequential implementation:** checks numbers one at a time using a
    single execution thread.
-   **Parallel implementation:** uses OpenMP to distribute loop
    iterations across multiple CPU threads.

The project compares the execution time of both implementations and
evaluates the effect of thread count and workload size on performance.

## 2. Objectives

-   Develop a sequential prime number finder in C++.
-   Implement a parallel version using OpenMP.
-   Distribute prime-checking work across multiple threads.
-   Measure execution time for different thread counts.
-   Compare sequential and parallel performance using speedup and
    parallel efficiency.
-   Analyze how workload size, thread count, and parallel overhead
    affect performance.

## 3. Technologies

| Technology          | Purpose                                       |
|---------------------|-----------------------------------------------|
| C++                 | Core programming language                     |
| OpenMP              | Shared-memory parallel programming            |
| GCC (`g++`)         | C++ compiler with OpenMP support              |
| Visual Studio Code  | Code editor                                   |
| Git and GitHub      | Version control and collaboration             |
| Python / Matplotlib | Optional result analysis and graph generation |

## 4. Project Structure

``` text
parallel-prime-finder/
│
├── src/
│   ├── main.cpp
│   ├── sequential.cpp
│   ├── sequential.h
│   ├── parallel.cpp
│   ├── parallel.h
│   ├── benchmark.cpp
│   ├── sequential_prime_finder.cpp
│   └── parallel_prime_finder.cpp
│
├── scripts/
│   └── plot_results.py
│
├── results/
│   ├── benchmark_results.csv
│   ├── benchmark_summary.csv
│   ├── benchmark_summary.md
│   ├── execution_time.png
│   ├── speedup.png
│   └── efficiency.png
│
├── docs/
│   └── methodology.md
│
├── tests/
│   └── test_cases.md
│
├── .gitignore
└── README.md
```

### File responsibilities

| File             | Responsibility                                                              |
|------------------|-----------------------------------------------------------------------------|
| `main.cpp`       | Reads input, runs both implementations, and displays comparison metrics    |
| `sequential.h`   | Declares the sequential functions                                           |
| `sequential.cpp` | Implements the primality test and sequential search                         |
| `parallel.h`     | Declares the parallel search function                                       |
| `parallel.cpp`   | Implements the OpenMP-based parallel search                                 |
| `benchmark.cpp`  | Runs every input size and thread count several times and writes the CSV     |
| `sequential_prime_finder.cpp` | Standalone program that runs only the sequential search  |
| `parallel_prime_finder.cpp` | Standalone program that runs only the OpenMP parallel search |
| `plot_results.py`| Reads the CSV and generates the graphs and a summary table                  |
| `results/`       | Stores benchmark data and generated graphs                                  |
| `docs/`          | Stores project methodology and documentation                                |
| `tests/`         | Stores test cases and expected results                                      |

## 5. How It Works

### 5.1 Prime checking

A number is prime if it is greater than 1 and has no positive divisors
other than 1 and itself.

The `isPrime()` function:

1.  Returns `false` for numbers less than 2.
2.  Checks possible divisors starting from 2.
3.  Stops when the divisor is greater than the square root of the
    number.
4.  Returns `false` if a divisor is found; otherwise, returns `true`.

The implementation uses `i <= n / i` as the loop condition to avoid
multiplying `i * i`, which could overflow for sufficiently large integer
values.

### 5.2 Sequential implementation

The sequential function loops from 2 to the user-provided limit. It
calls `isPrime()` for each number and stores prime numbers in a vector.

Only one thread performs the search.

### 5.3 Parallel implementation

The parallel function uses OpenMP to distribute the loop iterations
among a specified number of threads.

The main OpenMP concepts used are:

-   `omp_set_num_threads(numThreads)`: requests the desired number of
    threads for subsequent parallel regions.
-   `#pragma omp parallel`: creates a parallel region.
-   `omp_get_thread_num()`: identifies the current thread.
-   `#pragma omp for schedule(static)`: distributes loop iterations
    among the threads using static scheduling.

Each thread stores its prime numbers in a separate vector. After the
parallel region finishes, the program combines these thread-local
vectors into one result vector. This avoids multiple threads writing to
the same vector at the same time.

## 6. Building and Running

### Prerequisites

Install a GCC toolchain with OpenMP support, such as MinGW-w64 or MSYS2
on Windows.

> **TDM-GCC users:** OpenMP is an optional component that is not
> installed by default. If compiling fails with
> `cannot read spec file 'libgomp.spec'`, re-run the TDM-GCC installer,
> choose **Manage**, and enable **gcc → openmp**.

Check that GCC is available:

``` bash
g++ --version
```

### Compile

Run the following command from the project root directory:

``` bash
g++ -O2 -fopenmp src/main.cpp src/sequential.cpp src/parallel.cpp -o prime_finder
```

The `-fopenmp` option enables OpenMP support, while `-O2` enables
compiler optimizations.

### Run on Windows PowerShell

``` powershell
.\prime_finder.exe
```

### Run on Linux

``` bash
./prime_finder
```

### Example input

``` text
Enter upper limit: 1000000
Enter number of threads: 4
```

The program should display the number of primes found by each
implementation, their execution times, whether their results match, and
the calculated speedup and efficiency.

### Sequential-only program

`sequential_prime_finder.cpp` builds a separate program that runs only the
single-threaded search. It is useful for demonstrating the baseline on its
own. It does not need OpenMP.

``` bash
g++ -O2 src/sequential_prime_finder.cpp src/sequential.cpp -o sequential_prime_finder
./sequential_prime_finder
```

### Parallel-only program

`parallel_prime_finder.cpp` builds a separate program that runs only the
OpenMP search. Because it skips the sequential run, it is much faster
for large limits. Compare its time with `sequential_prime_finder` for
the same limit to work out the speedup.

``` bash
g++ -O2 -fopenmp src/parallel_prime_finder.cpp src/parallel.cpp src/sequential.cpp -o parallel_prime_finder
./parallel_prime_finder
```

`sequential.cpp` is included because the parallel search uses its
`isPrime()` function.

Each program has its own `main()`, so never compile `main.cpp`,
`benchmark.cpp`, `sequential_prime_finder.cpp` and
`parallel_prime_finder.cpp` together in one command.

| Program                   | Runs                                             |
|---------------------------|--------------------------------------------------|
| `sequential_prime_finder` | Sequential search only                           |
| `parallel_prime_finder`   | Parallel search only                             |
| `prime_finder`            | Both, then compares them (speedup, efficiency)   |
| `benchmark`               | Every size × thread count × 5 runs, writes CSV   |

### Benchmark and graphs

`benchmark.cpp` runs the full benchmark plan from section 8.4 (input
sizes 100,000, 500,000 and 1,000,000; 1–16 threads; 5 runs each) and
writes every run to `results/benchmark_results.csv`. Thread counts above
the number of logical processors are skipped.

``` bash
g++ -O2 -fopenmp src/benchmark.cpp src/sequential.cpp src/parallel.cpp -o benchmark
./benchmark
```

Then generate the graphs (requires Python 3 and `pip install matplotlib`):

``` bash
python scripts/plot_results.py
```

This writes the following to `results/`:

| File                    | Contents                                                        |
|-------------------------|-----------------------------------------------------------------|
| `execution_time.png`    | Parallel vs sequential time, one panel per input size           |
| `speedup.png`           | Speedup vs threads, compared with ideal linear speedup          |
| `efficiency.png`        | Parallel efficiency vs threads                                  |
| `benchmark_summary.csv` | Averaged numbers behind every graph                             |
| `benchmark_summary.md`  | The same summary as a Markdown table, ready for the report      |

Run both commands from the project root. Re-running the benchmark
overwrites the previous CSV.

![Speedup by thread count](results/speedup.png)

## 7. Testing

Use known prime counts to verify correctness.

| Upper limit | Expected number of primes |
|------------:|--------------------------:|
|         100 |                        25 |
|       1,000 |                       168 |
|      10,000 |                     1,229 |
|     100,000 |                     9,592 |
|   1,000,000 |                    78,498 |

The full list of test cases, including edge cases and invalid input, is in
[tests/test_cases.md](tests/test_cases.md).

For every test, verify that:

-   The sequential and parallel prime counts match.
-   The complete sequential and parallel result vectors match.
-   The output contains no duplicates.
-   The results are in ascending order.
-   The program handles small limits correctly.

Also test invalid input, such as a negative upper limit or a thread
count of zero. The application should reject invalid values rather than
attempting to run the benchmark.

## 8. Performance Evaluation

The project evaluates performance using execution time, speedup, and
parallel efficiency.

### 8.1 Execution time

Execution time is the time taken by an implementation to complete the
prime search. Record sequential and parallel execution times in
milliseconds or seconds.

### 8.2 Speedup

Speedup measures how much faster the parallel implementation is compared
with the sequential implementation.

$$
\text{Speedup} = \frac{T_{\text{sequential}}}{T_{\text{parallel}}}
$$

Where:

-   $T_{\text{sequential}}$ is the sequential execution time.
-   $T_{\text{parallel}}$ is the parallel execution time.

### 8.3 Parallel efficiency

Parallel efficiency measures how effectively the available threads are
being used.

$$
\text{Efficiency} = \frac{\text{Speedup}}{\text{Number of Threads}}
$$

To express efficiency as a percentage, multiply the result by 100.

### 8.4 Suggested benchmark plan

Test several input sizes, such as:

-   100,000
-   500,000
-   1,000,000

Test multiple thread counts supported by the computer, for example:

-   1
-   2
-   4
-   8
-   12
-   16

The best thread counts depend on the processor and runtime environment.
More threads do not always result in better performance.

### 8.5 Benchmarking guidelines

For more reliable measurements:

1.  Run each configuration multiple times (at least five is a useful
    starting point).
2.  Record every run and calculate the average execution time.
3.  Keep the compiler optimization flags the same for both
    implementations.
4.  Use the same input range for sequential and parallel comparisons.
5.  Avoid running other CPU-intensive applications during tests.
6.  Confirm that sequential and parallel outputs match.
7.  Record the actual hardware and compiler details with the results.
8.  Do not assume that the parallel version will always be faster,
    especially for small inputs where thread-management overhead can
    dominate.

The benchmark CSV can use the following columns:

``` text
input_limit,threads,run,sequential_ms,parallel_ms,speedup,efficiency
```

## 9. Expected Results

The project is expected to demonstrate that OpenMP can divide a
computational workload among multiple CPU threads.

For sufficiently large workloads, parallel execution may reduce the
total execution time. The amount of improvement depends on factors such
as:

-   Number of available CPU cores and logical processors.
-   Number of threads requested.
-   Input range and computational workload.
-   OpenMP scheduling and thread-management overhead.
-   Compiler optimizations and other running processes.

Results should be based on actual benchmark measurements rather than
assumed performance improvements.

## 10. Scope and Limitations

This project focuses on CPU-based shared-memory parallelism using
OpenMP.

It does not require:

-   A dedicated GPU.
-   A distributed computing cluster.
-   MPI or a network-based distributed system.

The initial implementation prioritizes correctness, workload
distribution, execution-time measurement, and comparison of sequential
and parallel execution.

## 11. Future Improvements

Possible extensions, if time permits, include:

-   Comparing OpenMP scheduling strategies such as `static`, `dynamic`,
    and `guided`.
-   Comparing different prime-finding algorithms, such as the Sieve of
    Eratosthenes.

## 12. Group Members

Add or update the group member details below:

-   Obaid Mohammad Amin
-   Muhammad Shoaib Idrees
-   Muhammad Hamza
-   Syed Ali Ahmed
-   Muhammad Zain Ansari

## 13. Conclusion

The Parallel Prime Number Finder demonstrates the practical application
of parallel computing to a computational problem. By implementing
sequential and OpenMP-based solutions, the project provides an
opportunity to study multithreading, workload distribution, scheduling,
execution-time measurement, speedup, and parallel efficiency.

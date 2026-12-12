#include "parallel.h"
#include "sequential.h"

#include <omp.h>

std::vector<int> parallelPrimeFinder(int limit, int numThreads) {
    omp_set_num_threads(numThreads);

    // One vector per thread, so no two threads write to the same vector.
    // The runtime may create fewer threads than requested, never more.
    std::vector<std::vector<int>> localPrimes(numThreads);

    #pragma omp parallel
    {
        int threadId = omp_get_thread_num();

        // schedule(static) gives each thread one contiguous block of
        // iterations, in thread-id order.
        #pragma omp for schedule(static)
        for (int i = 2; i <= limit; i++) {
            if (isPrime(i))
                localPrimes[threadId].push_back(i);
        }
    }

    // Each thread's block is contiguous and ascending, and the blocks are
    // ordered by thread id, so joining them in that order keeps the result sorted.
    std::vector<int> primes;
    std::size_t total = 0;
    for (const auto& local : localPrimes)
        total += local.size();
    primes.reserve(total);

    for (const auto& local : localPrimes)
        primes.insert(primes.end(), local.begin(), local.end());

    return primes;
}

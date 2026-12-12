#include "sequential.h"

bool isPrime(int n) {
    if (n < 2)
        return false;

    // i <= n / i avoids the overflow that i * i <= n could cause.
    for (int i = 2; i <= n / i; i++) {
        if (n % i == 0)
            return false;
    }

    return true;
}

std::vector<int> sequentialPrimeFinder(int limit) {
    std::vector<int> primes;

    for (int i = 2; i <= limit; i++) {
        if (isPrime(i))
            primes.push_back(i);
    }

    return primes;
}

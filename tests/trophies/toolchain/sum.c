#include "limit.h"

int main(void) {
    int sum = 0;
    for (int i = 1; i <= LIMIT; ++i)
        sum += i;
    return sum;
}

int n = 2;
while (n < 20) {
    int d = 2;
    int prime = 1;
    while (d * d <= n) {
        if (n % d == 0) { prime = 0; }
        d = d + 1;
    }
    if (prime) { print(n); }
    n = n + 1;
}

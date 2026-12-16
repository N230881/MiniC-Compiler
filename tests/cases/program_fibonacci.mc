int a = 0;
int b = 1;
int n = 0;
while (n < 10) {
    print(a);
    int c = a + b;
    a = b;
    b = c;
    n = n + 1;
}

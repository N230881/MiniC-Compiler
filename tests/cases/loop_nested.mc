int i = 1;
int total = 0;
while (i <= 3) {
    int j = 1;
    while (j <= 3) {
        if ((i + j) % 2 == 0) { total = total + i * j; }
        j = j + 1;
    }
    i = i + 1;
}
print(total);

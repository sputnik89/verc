void fill(int n, int *p)
{
  if (n == 0)
    return;
  p[n - 1] = n;
  fill(n - 1, p);
}

int entry(int n)
{
  if ((n < 1) || (n > 4))
    return 0;
  int a[4];
  fill(n, a);
  return a[0];
}

int entry(int n)
{
  if ((n < 1) || (n > 8))
    return 0;
  int a[n];
  a[n - 1] = 3;
  return a[n - 1];
}

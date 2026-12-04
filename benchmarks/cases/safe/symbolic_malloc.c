int entry(int n)
{
  if ((n < 1) || (n > 8))
    return 0;
  int *p = malloc(n * (sizeof(int)));
  if (!p)
    return 0;
  p[n - 1] = 7;
  int r = p[n - 1];
  free(p);
  return r;
}

void release(int n, int *p)
{
  if (n == 0)
  {
    free(p);
    return;
  }
  release(n - 1, p);
}

int entry(int n)
{
  if ((n < 1) || (n > 4))
    return 0;
  int *p = malloc(4);
  if (!p)
    return 0;
  release(n, p);
  *p = 3;
  return 0;
}

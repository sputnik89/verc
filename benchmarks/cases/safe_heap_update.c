int entry(int i, int j)
{
  if ((((i < 0) || (i >= 4)) || (j < 0)) || (j >= 4))
    return 0;
  int a[4] = {0};
  int *p = a;
  a[i] = 7;
  if (p[i] != 7)
    a[4] = 0;
  p[j] = 9;
  if ((i == j) && (a[i] != 9))
    a[4] = 0;
  return 0;
}

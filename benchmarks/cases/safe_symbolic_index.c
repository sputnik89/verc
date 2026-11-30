int entry(int i)
{
  if ((i < 0) || (i >= 4))
    return 0;
  int a[4] = {0};
  a[i] = 7;
  return a[i];
}

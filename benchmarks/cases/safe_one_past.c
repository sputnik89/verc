int entry(void)
{
  int a[2];
  int *p = &a[2];
  p[-1] = 7;
  return a[1];
}

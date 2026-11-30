int entry(void)
{
  int *p;
  {
    int a[1] = {3};
    p = a;
  }
  return *p;
}

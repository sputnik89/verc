void write(int *p)
{
  *p = 9;
}

int entry(void)
{
  int a[1];
  write(a);
  return a[0];
}

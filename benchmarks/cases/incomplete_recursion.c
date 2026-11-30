int descend(int n)
{
  if (n == 0)
    return 0;
  return descend(n - 1);
}

int entry(void)
{
  return descend(4);
}

int entry(int i)
{
  if ((i < 0) || (i >= 8))
    return 0;
  int a[8] = {0};
  for (int n = 0; n < 32; n++)
  {
    a[i] = n;
    int value = a[i];
  }

  return a[i];
}

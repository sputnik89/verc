int entry(int x)
{
  int *p = malloc(4);
  if (!p)
    return 0;
  if (x)
    free(p);
  else
  {
    *p = 7;
    free(p);
  }
  return 0;
}

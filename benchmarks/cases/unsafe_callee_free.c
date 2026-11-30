void release(int *p)
{
  free(p);
}

int entry(void)
{
  int *p = malloc(4);
  if (!p)
    return 0;
  release(p);
  return *p;
}

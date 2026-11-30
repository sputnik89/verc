int entry(void)
{
  int *p = malloc(4);
  if (!p)
    return 0;
  int *q = p;
  *q = 7;
  int r = *p;
  free(q);
  return r;
}

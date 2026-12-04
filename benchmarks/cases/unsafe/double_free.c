int entry(void)
{
  int *p = malloc(4);
  if (!p)
    return 0;
  int *q = p;
  free(q);
  free(p);
  return 0;
}

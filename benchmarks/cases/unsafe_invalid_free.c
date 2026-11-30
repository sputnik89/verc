int entry(void)
{
  int *p = malloc(8);
  if (!p)
    return 0;
  free(&p[1]);
  return 0;
}

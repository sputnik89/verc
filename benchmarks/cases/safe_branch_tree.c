int entry(int a, int b, int c, int d, int i)
{
  if ((i < 0) || (i >= 4))
    return 0;
  int values[4] = {0};
  if (a)
    values[i] = 1;
  else
    values[i] = 2;
  if (b)
    values[i] = 3;
  else
    values[i] = 4;
  if (c)
    values[i] = 5;
  else
    values[i] = 6;
  if (d)
    values[i] = 7;
  else
    values[i] = 8;
  return values[i];
}

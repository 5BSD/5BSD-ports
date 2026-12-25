#include <vector>

int
main()
{
	std::vector<int> values{1, 2, 3};
	return values.at(1) == 2 ? 0 : 1;
}

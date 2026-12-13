// SPDX-License-Identifier: GPL-3.0-only
// Copyright (c) 2026 25A Research Team
#include "numerics.hpp"
#include "intervals.hpp"
#include "vec3.h"

#include <cstdlib>
#include <iostream>

namespace {

void require(bool ok, const char* message) {
    if (ok) return;
    std::cerr << message << '\n';
    std::exit(EXIT_FAILURE);
}

}  // namespace

int main() {
    using namespace cumcm25a;

    const Vec3 direction(1.0, 2.0, 2.0);
    const Vec3 data(3.0, 0.0, 3.0);
    const Vec3 projection = direction * (data.dot(direction) / direction.norm2());
    require(projection.x == 1.0 && projection.y == 2.0 && projection.z == 2.0,
            "orthogonal projection has incorrect coordinates");
    require((data - projection).dot(direction) == 0.0, "projection residual is not orthogonal");
    require(std::abs(direction.normalized().norm() - 1.0) < 1e-14, "normalized vector is not unit length");

    double roots[4];
    require(solveQuadratic(1, -5, 6, roots) == 2 && roots[0] == 2 && roots[1] == 3,
            "incorrect distinct roots");
    require(solveQuadratic(0, 2, -8, roots) == 1 && roots[0] == 4, "incorrect linear root");
    require(solveQuadratic(1, 0, 1, roots) == 0, "complex roots reported as real");
    require(solveQuartic(0, 1, -6, 11, -6, roots) == 3, "cubic degree reduction failed");
    std::sort(roots, roots + 3);
    for (int i = 0; i < 3; ++i)
        require(std::abs(roots[i] - (i + 1)) < 1e-12, "incorrect cubic root");

    double lo, len, arg;
    require(cosGeqSet(0, -1, 0, &lo, &len) == 1 && std::abs(len - PI) < 1e-12,
            "wrong arc for a negative cosine amplitude");
    const Trig f{0, 0, 0, 0, 1};  // sin(2 theta), minimum at 3 pi / 4 in this arc
    for (int grid : {0, 32}) {
        const double value = minTrigInterval(f, lo, len, &arg, nullptr, grid);
        require(std::abs(value + 1) < 1e-12 && std::abs(f.eval(arg) - value) < 1e-12,
                "missing interior minimum");
    }
    const Trig cosine{0, 1, 0, 0, 0};
    require(minTrigInterval(cosine, 0, TWO_PI, nullptr, nullptr, 0) == -1,
            "lost half-angle singularity at pi");
    require(std::abs(minTrigInterval(cosine, 0, PI/2, nullptr, nullptr, 0)) < 1e-12,
            "minimum outside restricted arc");
    const auto merged = mergeWins({{2, 4}, {0, 2}, {1, 2}, {5, 6}});
    require(merged.size() == 2 && segLen(merged) == 5, "union double-counts intervals");
    const auto spans = mergeSegs({{0, 1, 2}, {1, 1.01, 1}, {1.01, 3, 2}}, 2, 0.02);
    require(spans.size() == 1 && segLen(spans) == 3, "gap tolerance or label filtering failed");
    std::cout << "Vector, polynomial, angular and interval checks passed\n";
}

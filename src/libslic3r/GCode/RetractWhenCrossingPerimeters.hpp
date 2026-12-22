#ifndef slic3r_RetractWhenCrossingPerimeters_hpp_
#define slic3r_RetractWhenCrossingPerimeters_hpp_

#include <cstddef>
#include <unordered_map>
#include <utility>
#include <vector>

#include "../AABBTreeIndirect.hpp"
#include "../BoundingBox.hpp"
#include "../Point.hpp"
#include "libslic3r/libslic3r.h"

namespace Slic3r {

// Forward declarations.
class ExPolygon;
class Layer;
class Polyline;

class RetractWhenCrossingPerimeters
{
public:
    // Travels tested by a generator that looked ahead, by layer and points.
    using Question = std::pair<const Layer*, Points>;
    struct QuestionHash { size_t operator()(const Question &q) const noexcept; };
    using Answers = std::unordered_map<Question, bool, QuestionHash>;
    // Looks travels up in `answers` until told otherwise, and adds those missing if `record`.
    void    set_answers(Answers *answers, bool record) { m_answers = answers; m_record = record; }

    bool    travel_inside_internal_regions(const Layer &layer, const Polyline &travel);

private:
    bool    test_travel(const Layer &layer, const Polyline &travel);

    Answers                            *m_answers{ nullptr };
    bool                                m_record{ false };
    // Last object layer visited, for which a cache of internal islands was created.
    const Layer                        *m_layer{ nullptr };
    // Internal islands only, referencing data owned by m_layer->regions()->surfaces().
    std::vector<const ExPolygon*>       m_internal_islands;
    // For the contour and then the holes of each island, the boxes of its runs of RunLength edges, the last one shorter.
    std::vector<std::vector<std::vector<BoundingBox>>> m_run_boxes;
    // Search structure over internal islands.
    using AABBTree = AABBTreeIndirect::Tree<2, coord_t>;
    AABBTree                            m_aabbtree_internal_islands;
};

} // namespace Slic3r

#endif // slic3r_RetractWhenCrossingPerimeters_hpp_

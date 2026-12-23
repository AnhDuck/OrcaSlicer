#include "../ClipperUtils.hpp"
#include "../Layer.hpp"
#include "../Polyline.hpp"
#include "libslic3r/Surface.hpp"
#include <algorithm>
#include <utility>
#include <vector>
#include "libslic3r/AABBTreeIndirect.hpp"
#include <cstddef>
#include <boost/container_hash/hash.hpp>
#include "libslic3r/ExPolygon.hpp"
#include "libslic3r/BoundingBox.hpp"
#include "libslic3r/libslic3r.h"
#include <cassert>
#include "libslic3r/Polygon.hpp"

#include "RetractWhenCrossingPerimeters.hpp"
#include "libslic3r/Point.hpp"
#include "libslic3r/SurfaceCollection.hpp"

namespace Slic3r {

static constexpr size_t RunLength = 32;

static std::vector<BoundingBox> boxes_of_runs(const Points &points)
{
    std::vector<BoundingBox> boxes;
    boxes.reserve(points.size() / RunLength + 1);
    for (size_t begin = 0; begin + 1 < points.size(); begin += RunLength) {
        // Both end points of each edge.
        BoundingBox bbox;
        for (size_t i = begin; i <= std::min(begin + RunLength, points.size() - 1); ++ i)
            bbox.merge(points[i]);
        boxes.emplace_back(bbox);
    }
    return boxes;
}

// Gives what ClipperUtils::clip_clipper_polygon_with_subject_bbox() does, passing over the runs of edges beside the box.
static Polygon clip_polygon_with_bbox(const Points &src, const std::vector<BoundingBox> &run_boxes, const BoundingBox &bbox)
{
    Polygon      out;
    const size_t cnt = src.size();
    if (cnt < 3)
        return out;

    auto sides_of = [&bbox](const Point &min, const Point &max) {
        return int(max.x() < bbox.min.x()) + int(min.x() > bbox.max.x()) * 2 + int(max.y() < bbox.min.y()) * 8 + int(min.y() > bbox.max.y()) * 4;
    };
    auto sides = [&sides_of](const Point &p) { return sides_of(p, p); };

    int          sides_prev = sides(src.back());
    int          sides_this = sides(src.front());
    const size_t last       = cnt - 1;
    for (size_t i = 0; i < last;) {
        if (i % RunLength == 0 && i + RunLength <= last)
            if (const BoundingBox &run = run_boxes[i / RunLength]; (sides_prev & sides_of(run.min, run.max)) != 0) {
                // All these points, the one before and the one after are outside at the same side.
                i += RunLength;
                sides_this = sides(src[i]);
                continue;
            }
        const int sides_next = sides(src[i + 1]);
        if (sides_this == 0 || (sides_prev & sides_this & sides_next) == 0) {
            out.points.emplace_back(src[i]);
            sides_prev = sides_this;
        }
        sides_this = sides_next;
        ++ i;
    }
    if (! out.points.empty() && (sides_this == 0 || (sides_prev & sides_this & sides(out.points.front())) == 0))
        out.points.emplace_back(src.back());
    return out;
}

size_t RetractWhenCrossingPerimeters::QuestionHash::operator()(const Question &q) const noexcept
{
    size_t seed = q.second.size();
    for (const Point &p : q.second) {
        boost::hash_combine(seed, p.x());
        boost::hash_combine(seed, p.y());
    }
    return seed;
}

bool RetractWhenCrossingPerimeters::travel_inside_internal_regions(const Layer &layer, const Polyline &travel)
{
    if (m_answers == nullptr)
        return this->test_travel(layer, travel);
    Question question{ &layer, travel.points };
    if (auto it = m_answers->find(question); it != m_answers->end())
        return it->second;
    const bool inside = this->test_travel(layer, travel);
    if (m_record)
        m_answers->emplace(std::move(question), inside);
    return inside;
}

bool RetractWhenCrossingPerimeters::test_travel(const Layer &layer, const Polyline &travel)
{
    if (m_layer != &layer) {
        // Update cache.
        m_layer = &layer;
        m_internal_islands.clear();
        m_aabbtree_internal_islands.clear();
        m_run_boxes.clear();
        // Collect expolygons of internal slices.
        for (const LayerRegion *layerm : layer.regions())
            for (const Surface &surface : layerm->get_slices().surfaces)
                if (surface.is_internal())
                    m_internal_islands.emplace_back(&surface.expolygon);
        // Calculate bounding boxes of internal slices.
        std::vector<AABBTreeIndirect::BoundingBoxWrapper> bboxes;
        bboxes.reserve(m_internal_islands.size());
        for (size_t i = 0; i < m_internal_islands.size(); ++ i)
            bboxes.emplace_back(i, get_extents(*m_internal_islands[i]));
        // They are filled for an island once a travel comes near it.
        m_run_boxes.resize(m_internal_islands.size());
        // Build AABB tree over bounding boxes of internal slices.
        m_aabbtree_internal_islands.build_modify_input(bboxes);
    }

    BoundingBox           bbox_travel = get_extents(travel);
    AABBTree::BoundingBox bbox_travel_eigen{ bbox_travel.min, bbox_travel.max };
    int result = -1;
    bbox_travel.offset(SCALED_EPSILON);
    AABBTreeIndirect::traverse(m_aabbtree_internal_islands, 
        [&bbox_travel_eigen](const AABBTree::Node &node) {
            return bbox_travel_eigen.intersects(node.bbox);
        },
        [&travel, &bbox_travel, &result, &islands = m_internal_islands, &run_boxes = m_run_boxes](const AABBTree::Node &node) {
            assert(node.is_leaf());
            assert(node.is_valid());
            const ExPolygon &island      = *islands[node.idx];
            auto            &island_runs = run_boxes[node.idx];
            if (island_runs.empty())
                for (size_t i = 0; i < island.num_contours(); ++ i)
                    island_runs.emplace_back(boxes_of_runs(island.contour_or_hole(i).points));
            Polygons clipped;
            for (size_t i = 0; i < island.num_contours(); ++ i)
                if (Polygon polygon = clip_polygon_with_bbox(island.contour_or_hole(i).points, island_runs[i], bbox_travel); ! polygon.empty())
                    clipped.emplace_back(std::move(polygon));
            if (diff_pl(travel, clipped).empty()) {
                // Travel path is completely inside an "internal" island. Don't retract.
                result = int(node.idx);
                // Stop traversal.
                return false;
            }
            // Continue traversal.
            return true;
        });
    return result != -1;
}

} // namespace Slic3r

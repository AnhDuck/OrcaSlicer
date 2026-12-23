#ifndef slic3r_AvoidCrossingPerimeters_hpp_
#define slic3r_AvoidCrossingPerimeters_hpp_

#include "../ExPolygon.hpp"
#include "../EdgeGrid.hpp"
#include "../ConnectedBodies.hpp"
#include "libslic3r/Polyline.hpp"
#include "libslic3r/Polygon.hpp"
#include "libslic3r/BoundingBox.hpp"
#include <cstddef>
#include <memory>
#include <unordered_map>
#include <vector>
#include "libslic3r/MultiMaterialSegmentation.hpp"

namespace Slic3r {

// Forward declarations.
class GCode;
class Layer;
class Point;

class AvoidCrossingPerimeters
{
public:
    // Routing around the objects vs. inside a single object.
    void        use_external_mp(bool use = true) { m_use_external_mp = use; };
    bool        used_external_mp() const { return m_use_external_mp; }
    void        use_external_mp_once()  { m_use_external_mp_once = true; }
    bool        used_external_mp_once() const { return m_use_external_mp_once; }
    void        disable_once()          { m_disabled_once = true; }
    bool        disabled_once() const   { return m_disabled_once; }
    void        reset_once_modifiers()  { m_use_external_mp_once = false; m_disabled_once = false; }

    // What planning travels on a layer needs of its outlines. It depends on nothing but the sliced layers, so it can be
    // computed ahead of the generator, on any thread.
    struct LayerOutlines {
        const Layer             *layer { nullptr };
        // Lslices offseted by half an external perimeter width. Used for detection if line or polyline is inside of any polygon.
        ExPolygons               lslices_offset;
        std::vector<BoundingBox> lslices_offset_bboxes;
        // Tells whether an outline of lslices_offset holds a point. Only for the thread that plans the travels.
        std::unique_ptr<IslandLocator> lslices_offset_locator { std::make_unique<IslandLocator>(lslices_offset, 0, false) };
        // Used for detection of line or polyline is inside of any polygon. It points into lslices_offset.
        EdgeGrid::Grid           grid_lslice;
        // The boundaries that travels inside and outside the object follow.
        Polygons                 internal;
        Polygons                 external;

        LayerOutlines() = default;
        explicit LayerOutlines(const Layer &layer);
        LayerOutlines(const LayerOutlines &) = delete;
        LayerOutlines &operator=(const LayerOutlines &) = delete;
    };
    using LayerOutlinesPtr = std::shared_ptr<const LayerOutlines>;

    // The outlines of the layers about to be printed. Those of any other layer are computed when they are needed.
    void        set_precomputed_layers(std::vector<LayerOutlinesPtr> &&layers) { m_precomputed_layers = std::move(layers); }

    // Travels planned by a generator that looked ahead. A travel is looked up by all it depends on, so a guess that was
    // wrong is never used, only planned again.
    struct Question {
        const Layer *layer { nullptr };
        // The layer init_layer() was called for, and the one the boundary was made for.
        const Layer *outlines_layer { nullptr };
        const Layer *boundary_layer { nullptr };
        bool         external { false };
        bool         z_lift { false };
        bool         detour_percent { false };
        double       max_detour { 0. };
        Point        origin;
        Point        start;
        Point        end;
        // Of the boundary before planning, undefined for none.
        BoundingBox  boundary_bbox;

        bool operator==(const Question &rhs) const;
    };
    struct QuestionHash { size_t operator()(const Question &q) const noexcept; };
    struct Answer {
        Polyline     travel;
        bool         could_be_wipe_disabled { false };
        const Layer *boundary_layer { nullptr };
        BoundingBox  boundary_bbox;
    };
    using Answers = std::unordered_map<Question, Answer, QuestionHash>;
    // Looks travels up in `answers` until told otherwise, and adds those missing if `record`.
    void        set_answers(Answers *answers, bool record) { m_answers = answers; m_record = record; }

    void        init_layer(const Layer &layer);

    Polyline    travel_to(const GCode& gcodegen, const Point& point)
    {
        bool could_be_wipe_disabled;
        return this->travel_to(gcodegen, point, &could_be_wipe_disabled);
    }

    Polyline    travel_to(const GCode& gcodegen, const Point& point, bool* could_be_wipe_disabled);

    struct Boundary {
        // Collection of boundaries used for detection of crossing perimeters for travels
        Polygons                        boundaries;
        // Bounding box of boundaries
        BoundingBoxf                    bbox;
        // Precomputed distances of all points in boundaries
        std::vector<std::vector<float>> boundaries_params;
        // Used for detection of intersection between line and any polygon from boundaries
        EdgeGrid::Grid                  grid;
        // The layer it was made for and the box of its grid; null and undefined for none.
        const Layer                    *layer { nullptr };
        BoundingBox                     grid_bbox;
        // Only the two above are up to date: the last travel was looked up and not planned.
        bool                            outdated { false };

        void clear()
        {
            boundaries.clear();
            boundaries_params.clear();
            layer     = nullptr;
            grid_bbox = BoundingBox();
            outdated  = false;
        }
    };

private:
    bool           m_use_external_mp { false };
    // just for the next travel move
    bool           m_use_external_mp_once { false };
    // this flag disables reduce_crossing_wall just for the next travel move
    // we enable it by default for the first travel move in print
    bool           m_disabled_once { true };

    LayerOutlinesPtr outlines_of(const Layer &layer) const;
    Polyline         plan_travel(const GCode &gcodegen, const Question &question, bool *could_be_wipe_disabled);

    Answers       *m_answers { nullptr };
    bool           m_record { false };

    std::vector<LayerOutlinesPtr> m_precomputed_layers;
    // Of the layer that init_layer() was last called for.
    LayerOutlinesPtr m_outlines { std::make_shared<const LayerOutlines>() };
    // Store all needed data for travels inside object
    Boundary m_internal;
    // Store all needed data for travels outside object
    Boundary m_external;
};

} // namespace Slic3r

#endif // slic3r_AvoidCrossingPerimeters_hpp_

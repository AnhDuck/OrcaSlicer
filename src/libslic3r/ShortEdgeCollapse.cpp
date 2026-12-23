#include "ShortEdgeCollapse.hpp"
#include "Point.hpp"
#include "TriangleMesh.hpp"
#include "libslic3r/NormalUtils.hpp"
#include "libslic3r/PortableRandom.hpp"

#include <cstddef>
#include <cstdint>
#include <functional>
#include <unordered_map>
#include <unordered_set>
#include <random>
#include <algorithm>
#include <utility>
#include <vector>

namespace Slic3r {

void its_short_edge_collpase(indexed_triangle_set &mesh, size_t target_triangle_count, const std::function<void()> &throw_if_canceled) {
    // The triangles are visited in random order, so what a visit reads of a vertex or of a triangle is kept together.
    struct Vertex {
        Vec3f    position;
        // see below
        float    min_dot_product;
        // whenever vertex is removed, its mapping is update to the index of vertex with wich it merged
        uint32_t mapped_to;
    };
    std::vector<Vertex> vertices(mesh.vertices.size());
    for (size_t idx = 0; idx < vertices.size(); ++idx) {
        vertices[idx] = { mesh.vertices[idx], 1.f, uint32_t(idx) };
    }
    // Algorithm uses get_final_index query to get the actual vertex index. The query also updates all mappings on the way, essentially flattening the mapping
    auto get_final_index = [&vertices](uint32_t orig_index) {
        uint32_t idx = orig_index;
        while (vertices[idx].mapped_to != idx) {
            idx = vertices[idx].mapped_to;
        }
        for (uint32_t i = orig_index; i != idx;) {
            i = std::exchange(vertices[i].mapped_to, idx);
        }
        return idx;
    };

    // if face is removed, mark it here
    std::vector<bool> face_removal_flags(mesh.indices.size(), false);

    struct Triangle {
        Vec3i32 vertices;
        Vec3i32 neighbors;
    };
    std::vector<Triangle> triangles(mesh.indices.size());
    {
        const std::vector<Vec3i32> neighbors = its_face_neighbors_par(mesh);
        for (size_t face_idx = 0; face_idx < triangles.size(); ++face_idx)
            triangles[face_idx] = { mesh.indices[face_idx], neighbors[face_idx] };
    }
    throw_if_canceled();

    // now compute vertices dot product - this is used during edge collapse,
    // to determine which vertex to remove and which to keep;  We try to keep the one with larger angle, because it defines the shape "more".
    // The min vertex dot product is lowest dot product of its normal with the normals of faces around it.
    // the lower the dot product, the more we want to keep the vertex
    // NOTE: This score is not updated, even though the decimation does change the mesh. It saves computation time, and there are no strong reasons to update.
    {
        std::vector<Vec3f> face_normals = its_face_normals(mesh);
        std::vector<Vec3f> vertex_normals = NormalUtils::create_normals(mesh);

        for (size_t face_idx = 0; face_idx < mesh.indices.size(); ++face_idx) {
            Vec3i32 t = mesh.indices[face_idx];
            Vec3f n = face_normals[face_idx];
            for (int i = 0; i < 3; ++i) {
                float &min_dot_product = vertices[t[i]].min_dot_product;
                min_dot_product = std::min(min_dot_product, n.dot(vertex_normals[t[i]]));
            }
        }
    }
    throw_if_canceled();

    // lambda to remove face. It flags the face as removed, and updates neighbourhood info
    auto remove_face = [&triangles, &face_removal_flags](int face_idx, int other_face_idx) {
        if (face_idx < 0) {
            return;
        }
        face_removal_flags[face_idx] = true;
        Vec3i32 neighbors = triangles[face_idx].neighbors;
        int n_a = neighbors[0] != other_face_idx ? neighbors[0] : neighbors[1];
        int n_b = neighbors[2] != other_face_idx ? neighbors[2] : neighbors[1];
        if (n_a > 0)
            for (int &n : triangles[n_a].neighbors) {
                if (n == face_idx) {
                    n = n_b;
                    break;
                }
            }
        if (n_b > 0)
            for (int &n : triangles[n_b].neighbors) {
                if (n == face_idx) {
                    n = n_a;
                    break;
                }
            }
    };

    std::mt19937_64 generator { 27644437 };// default constant seed! so that results are deterministic
    std::vector<uint32_t> face_indices(mesh.indices.size());
    for (size_t idx = 0; idx < face_indices.size(); ++idx) {
        face_indices[idx] = uint32_t(idx);
    }
    //tmp face indices used only for swapping
    std::vector<uint32_t> tmp_face_indices(mesh.indices.size());

    float decimation_ratio = 1.0f; // decimation ratio updated in each iteration. it is number of removed triangles / number of all
    float edge_len = 0.2f; // Allowed collapsible edge size. Starts low, but is gradually increased

    while (face_indices.size() > target_triangle_count) {
        // simpple func to increase the edge len - if decimation ratio is low, it increases the len up to twice, if decimation ratio is high, increments are low
        edge_len = edge_len * (1.0f + 1.0 - decimation_ratio);
        float max_edge_len_squared = edge_len * edge_len;

        //shuffle the faces and traverse in random order, this MASSIVELY improves the quality of the result
        portable::shuffle(face_indices.begin(), face_indices.end(), generator);
        
        int allowed_face_removals = int(face_indices.size()) - int(target_triangle_count);
        throw_if_canceled();
        size_t visited = 0;
        for (const uint32_t &face_idx : face_indices) {
            if (++visited % 8192 == 0) {
                throw_if_canceled();
            }
            if (face_removal_flags[face_idx]) {
                // if face already removed from previous collapses, skip (each collapse removes two triangles [at least] )
                continue;
            }

            // look at each edge if it is good candidate for collapse
            for (size_t edge_idx = 0; edge_idx < 3; ++edge_idx) {
                uint32_t vertex_index_keep = get_final_index(triangles[face_idx].vertices[edge_idx]);
                uint32_t vertex_index_remove = get_final_index(triangles[face_idx].vertices[(edge_idx + 1) % 3]);
                //check distance, skip long edges
                if ((vertices[vertex_index_keep].position - vertices[vertex_index_remove].position).squaredNorm()
                        > max_edge_len_squared) {
                    continue;
                }
                // swap indexes if vertex_index_keep has higher dot product (we want to keep low dot product vertices)
                if (vertices[vertex_index_remove].min_dot_product < vertices[vertex_index_keep].min_dot_product) {
                    std::swap(vertex_index_keep, vertex_index_remove);
                }

                //remove vertex
                {
                    // map its index to the index of the kept vertex
                    vertices[vertex_index_remove].mapped_to = vertices[vertex_index_keep].mapped_to;
                }

                int neighbor_to_remove_face_idx = triangles[face_idx].neighbors[edge_idx];
                // remove faces
                remove_face(face_idx, neighbor_to_remove_face_idx);
                remove_face(neighbor_to_remove_face_idx, face_idx);
                allowed_face_removals-=2;

                // break. this triangle is done
                break;
            }

            if (allowed_face_removals <= 0) { break; }
        }

        // filter face_indices, remove those that have been collapsed
        size_t prev_size = face_indices.size();
        tmp_face_indices.clear();
        for (uint32_t face_idx : face_indices) {
            if (!face_removal_flags[face_idx]){
                tmp_face_indices.push_back(face_idx);
            }
        }
        face_indices.swap(tmp_face_indices);

        decimation_ratio = float(prev_size - face_indices.size()) / float(prev_size);
        //std::cout << " DECIMATION RATIO: " << decimation_ratio << std::endl;
    }

    //Extract the result mesh
    std::unordered_map<size_t, size_t> final_vertices_mapping;
    std::vector<Vec3f> final_vertices;
    std::vector<Vec3i32> final_indices;
    final_indices.reserve(face_indices.size());
    for (size_t idx : face_indices) {
        Vec3i32 final_face;
        for (size_t i = 0; i < 3; ++i) {
            final_face[i] = get_final_index(triangles[idx].vertices[i]);
        }
        if (final_face[0] == final_face[1] || final_face[1] == final_face[2] || final_face[2] == final_face[0]) {
            continue; // discard degenerate triangles
        }

        for (size_t i = 0; i < 3; ++i) {
            if (final_vertices_mapping.find(final_face[i]) == final_vertices_mapping.end()) {
                final_vertices_mapping[final_face[i]] = final_vertices.size();
                final_vertices.push_back(mesh.vertices[final_face[i]]);
            }
            final_face[i] = final_vertices_mapping[final_face[i]];
        }

        final_indices.push_back(final_face);
    }

    mesh.vertices = final_vertices;
    mesh.indices = final_indices;
}

} //namespace Slic3r

